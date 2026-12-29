# The puller: how kernels get to our own host

`pull.py` runs on the web server, as the user that owns the served folder. Every 15 minutes it asks GitHub
for approved releases, fetches what is new, and compares what is published with what GitHub shows. The top of
the script says what it checks and in what order; `ci/kit.py`, installed beside it, holds the rules.
**The server fetches; nothing pushes to it.** GitHub holds no key to the server, and the server holds none to
GitHub: the releases are public.

It needs python3 (3.11 or later), curl for the installation, and a systemd user session that stays without a login
(`loginctl enable-linger`). No root.

## Install, then switch on

From a copy of this repo on the server:

```
mirror/install.sh                                         # installs; switches nothing on
echo REPO=owner/name > ~/kernel-pull/repo                 # the public repo
systemctl --user start kernel-pull.service                # one run by hand; waits until it ends
journalctl --user -u kernel-pull -n 50
systemctl --user enable --now kernel-pull.timer           # from now on by itself
```

Off again: `systemctl --user disable --now kernel-pull.timer`. Run `mirror/install.sh` again to update.
Everything is in `~/kernel-pull`: the script, `kit.py`, `cosign` (pinned by sha256, checked at each run), `repo`, and
`incoming/`, the private folder where a kit waits until it is whole. That folder must be on the same disk as
`/srv/kernel`; the script refuses otherwise.

## What the web server and the cache must do

- `KREL/...` never changes and may be kept for a year; `LATEST-*` must be asked for each time. In Caddy (tested
  with 2.11), inside the site's block:

  ```
  @kit {
  	path_regexp ^/[0-9.]+-fusion[0-9]+/
  	file
  }
  header @kit Cache-Control "public, max-age=31536000, immutable"
  header /LATEST-* Cache-Control "no-cache"
  ```

  `file` matters: without it a "not found" for a kernel that comes tomorrow would be kept for a year too.
- Cloudflare caches by file extension, and `.deb` and `.xz` are not on its default list. Without a cache rule
  every box downloads from the server itself. The rule: when the path contains `-fusion`, eligible for cache,
  edge TTL from the origin's `Cache-Control` header, and no caching when there is none.
- Cloudflare never caches a file over 512 MB. Ours stay under 500 MB (`ci/kit.py`), the source
  archive too (about 165 MB).

## When something is wrong

A run that refuses a release says why in the journal, ends with exit code 1, and tries again 15 minutes
later; the other releases still come. A failed unit shows in `systemctl --user --failed`. Nothing sends
an alarm.

- **A bad kernel was approved.** The puller has no way back, on purpose: approve a newer one, and `LATEST-ARCH`
  moves to it.
- **"GitHub has another FILE now"**, **"GitHub no longer shows FILE"**: somebody changed, removed or hid part of an
  approved release. The host keeps what it has. Find out who, and why. The unit fails until it is as before.
- **"LATEST-ARCH does not move to KREL"**: that published folder is not whole, or a file in it is not the signed one.
  `LATEST-ARCH` stays at a good kernel. Look at the folder, then move it away by hand; the next run fetches it anew.
- **"something that is no kit has its place"**: a link, a file or an unfinished folder lies where a kit belongs.
  Look at it, then move it away by hand.
