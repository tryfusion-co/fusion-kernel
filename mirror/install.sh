#!/bin/bash
# Put the puller in this user's home, switched OFF. Run it on the web server, as the user that owns
# /srv/kernel, from a copy of this repo. No root. Run it again to update; it never starts or enables
# anything, and leaves ~/kernel-pull/repo as it is. Each file is checked first, then renamed into place;
# it waits for a run that is at work.
set -euo pipefail
umask 022
HERE=$(cd "$(dirname "$0")" && pwd); D=$HOME/kernel-pull; U=$HOME/.config/systemd/user
SHA=$(sed -n 's/^COSIGN_SHA256 = "\([0-9a-f]\{64\}\)".*/\1/p' "$HERE/pull.py")
[ -n "$SHA" ] || { echo "install: no pin for cosign in pull.py" >&2; exit 1; }
good() { [ -f "$1" ] && echo "$SHA  $1" | sha256sum -c --quiet > /dev/null 2>&1; }
put() { install -m "$1" "$2" "$3.new"; mv "$3.new" "$3"; }
mkdir -p "$D" "$U"; chmod 700 "$D"
exec 9> "$D/lock"; flock 9
if ! good "$D/cosign"; then
  "$HERE/../ci/get-cosign.sh" "$D/cosign.new"
  good "$D/cosign.new" || { echo "install: cosign is not the pinned one; nothing changed" >&2; exit 1; }
  mv "$D/cosign.new" "$D/cosign"
fi
put 644 "$HERE/../ci/kit.py" "$D/kit.py"
put 755 "$HERE/pull.py" "$D/pull.py"
for f in kernel-pull.service kernel-pull.timer; do put 644 "$HERE/$f" "$U/$f"; done
systemctl --user daemon-reload
echo "installed; the timer is $(systemctl --user is-enabled kernel-pull.timer || true), $(systemctl --user is-active kernel-pull.timer || true)"
