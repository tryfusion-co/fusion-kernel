# Fusion kernel

The Linux kernel our boxes run: an official stable release from kernel.org, a few patches, and the
configs and scripts that build it, for **amd64** and **arm64**. Each binary we give out has its exact
source beside it.

**No private kernel code.** Every patch in `patches/` is meant for upstream Linux, and leaves this
repo once the stable release we build contains it.

| | |
|---|---|
| Release built from this tree | [`VERSION`](VERSION) (`7.3.11-fusion1` = Linux 7.3.11, our revision 1) |
| Patches | [`patches/series`](patches/series): three fixes for ring resets in the `igc` driver (Intel i225/i226) when XDP programs or AF_XDP sockets come and go. Each patch explains its bug. |
| Config | one per architecture: [`config/`](config/README.md) |
| Architectures | amd64: in use. arm64: machines with UEFI and ACPI only; [what small boards still need](docs/arm64.md) |

## Build it

You need git, docker, about 35 GB of disk and a few hours on 4 CPUs. Each architecture is built on its
own kind of machine; there is no cross build.

```
ci/container.sh                       # what VERSION names; packages in build/7.3.11/
ci/container.sh --rev 2 7.3.11        # another revision
ci/container.sh --apply-only 7.3.12   # only: do the patches apply?
ci/container.sh --no-debug 7.3.11     # quick test build, without BTF
```

`ci/container.sh` runs `build.sh` in the toolchain of `ci/Dockerfile`: Debian 13 by digest, packages
from one day of snapshot.debian.org. You can run `build.sh` alone on any Debian 13 with those packages.

`build.sh` downloads the tarball, checks kernel.org's signed checksum list and the PGP signature of
the tarball against the keys pinned in `keys/`, applies the patches with no fuzz, builds the Debian
packages, and writes `build-info-KREL.txt` (compiler, hashes, patches). `KREL` is the release name,
as `uname -r` prints it.

## What a release holds

One release is one architecture: `kKREL-ARCH`, with its own copy of the source. It is made once, whole, and never
changed. `ARCH` is `amd64` or `arm64`. A file name never means one architecture without saying so. `ci/kit.py`
has the exact list; a release with a file more or less is refused.

| File | What |
|---|---|
| `linux-image-KREL_KREL_ARCH.deb`, `linux-headers-KREL_KREL_ARCH.deb` | the kernel with its modules; headers to build other modules |
| `linux-VERSION.tar.xz`, `.tar.sign` | the source, as kernel.org published it, and its signature |
| `kernel-build-KREL.tar` | this repo at the commit built: patches, configs, scripts |
| `config-KREL-ARCH`, `build-info-KREL-ARCH.txt`, `candidate-ARCH.env` | facts about the build |
| `BUILD-SHA256SUMS-ARCH`, `.bundle` | the list of all of the above for ARCH, signed by the build workflow |
| `linux-fusion-fixes-KREL_KREL_ARCH.deb` | tells software which fixes this kernel carries, and for which `igc` binary |
| `release-ARCH.env` | facts about the approval, with the stress run and the sha256 of its evidence |
| `SHA256SUMS-ARCH`, `.bundle` | the list of what a box installs, signed by the approve workflow |

**Our own host** gives out the same files under the same names, each architecture in its own folder:
`https://kernel.tryfusion.co/KREL/ARCH/<file>`, and `https://kernel.tryfusion.co/LATEST-ARCH`, a hint that
nobody signs: no box moves because of it. The host fetches approved kernels from GitHub by itself after the
same checks as below ([`mirror/`](mirror/README.md)). Nothing published there is changed or removed. No file
is over 500 MB, as the cache in front of the host keeps nothing over 512 MB.

A box takes only its own architecture. The signer is the same for both, so the name of the list is not
enough: a box must also find its architecture as `ARCH=` in the signed `release-ARCH.env`, and dpkg refuses
a package of another architecture.

To rebuild from the release alone, unpack `kernel-build-KREL.tar`, put the tarball and its signature in
`build/VERSION/`, and run `ci/container.sh --epoch N` with the epoch from `build-info-KREL-ARCH.txt`. The
build still fetches kernel.org's signed list of checksums.

## Candidate, then approved

1. **Build.** When `VERSION` changes on `main`, or by hand, `build.yml` builds each architecture on a
   GitHub-hosted runner of its own kind and signs the result. The candidate is an **artifact of that run**,
   `candidate-KREL-ARCH`, kept for 90 days with its source inside. It is no release and makes no tag. The two
   architectures do not wait for each other. When something fails, "Re-run failed jobs" goes on; to build
   again, start a new run. **GitHub allows a rerun for 30 days, and a new run is refused once a tag has the name:**
   an architecture that failed for longer than that, after the other got its tag, needs the next number. A change
   to patches or config without a new `VERSION` builds nothing.
2. **Test.** Get it with `gh run download RUN -n candidate-KREL-ARCH`. A person runs the stress test on
   **that image**, on a real machine of that architecture with an i226 port: 5000 cycles of attaching and
   detaching XDP and AF_XDP under traffic, with no warning, no IOMMU fault and no TX timeout. They keep the
   evidence (logs, traces, how the machine was set up) and write the `stress-pass` file, each line once:

   ```
   arch=amd64
   verdict=CLEAN
   mode=patched
   kernel=KREL                     as uname -r says on the machine
   igc_build_id=...                of the module that ran
   image_sha256=...                of the linux-image package that was installed
   cycles=5000
   layout=paired
   iface=port0                     an alias, port0 to port9
   taint=0
   run=UUID                        a new random one: cat /proc/sys/kernel/random/uuid
   evidence_sha256=...             of the file that holds the evidence
   ```

   **This file becomes public.** The real names of the machine, the port and the run stay in the evidence, which
   does not. Write the UUID into the evidence too.
3. **Tag.** The owner makes the tag `kKREL-ARCH` on the commit that was built, for each architecture when its own
   run is done. Only the owner can; this uses the name up for good. A change after that needs the next number.
4. **Approve.** `gh workflow run approve.yml --ref kKREL-ARCH -f run_id=RUN -F stress_pass=@stress-pass`.
   The workflow checks the pass against this very candidate and stops. **The owner reads the evidence,**
   compares its sha256 with the one in the log, and says yes. Then the workflow signs and publishes the
   release: a draft first, public when GitHub shows every file with our sha256. The packages do not change.
   Our own host fetches the new kernel within about 17 minutes.

One architecture can be approved alone; the other gets its own release after its own run.

**What this does not prove.** The checks show that a pass fits the candidate, not that a test ran: all it
says could be made up from public facts. That a person looks at the evidence is the guard, and an accepted
limit. The signed `release-ARCH.env` keeps the run's UUID and the sha256 of the evidence, so that anybody
who holds the evidence can show later what was looked at.

**Who decides what boxes run.** Boxes accept what `approve.yml` signed on a tag `kKREL-ARCH`. Whoever can make
such a tag can put other content in that file, so the repo's settings are part of the lock:
[`docs/settings.md`](docs/settings.md).

## Check a download

With [cosign](https://github.com/sigstore/cosign) and Python 3.11 or later, all files of the release in
`DIR`, and this repo's `owner/name` on GitHub:

```
REPO_SLUG=owner/name ci/kit.py verify approved DIR KREL amd64
```

It checks both signatures, that both came from one commit, and every file. No secret key signs our releases:
cosign asks GitHub which workflow is running and records it in a public log. The signature says "this
workflow of this repo made this file".

## An urgent security fix

There is no shorter way: only GitHub's own candidate can be approved, and only a stress run on that candidate
counts. A build of a point release takes hours, so start it at once: put the new name in `VERSION`.

A build on a large machine of your own (`ci/container.sh`) is a **private preview**: it shows early that the
patches hold and that the machine starts. It gives no pass, as its image has another sha256.

## The module key

The kernel makes a new key in each build, signs its modules with it and keeps the certificate. `build.sh` has
the key written to memory (`/dev/shm`), never to the disk, and removes it at the end. In the container that
memory goes with the container, even when the build is killed. So nobody, we included, can sign a module for
a kernel later, and there is no key to lose. Two results:

- **Rebuilds.** Two builds of one commit differ in the module signatures, in the certificate inside
  `vmlinuz` and in its build id. The code is the same.
- **Modules built later.** The kernel loads a module without a signature and marks itself tainted
  (`MODULE_SIG_FORCE` is off). With kernel lockdown on it refuses. A module we need belongs in this
  build.

## Move to a new stable release

`stable.yml` checks every day whether the newest point release takes our patches. By hand:
`./build.sh --apply-only 7.3.12`.

- **Exit 0**: put `7.3.12-fusion1` in `VERSION`, read `new-symbols.txt` after the build, test, approve.
- **Exit 11**: a patch is already in that release. Find the upstream commit, then drop our copy from
  `patches/` and `patches/series`, and write `upstream:7.3.12` for it in `fixes.txt`.
- **Exit 10**: a patch no longer fits. Rebase it in a linux-stable tree with `git am -3`.

Both architectures move together: one `VERSION`, one set of patches.

## Pull requests

A pull request is checked and built with no secret and no right to write. Run `ci/checks.sh` first. It
also fails on keys, addresses and names that do not belong in a public repo (`ci/check-public.py`).
A fix for the kernel itself should go to the kernel's own mailing lists.

## Licences

- `patches/`, `config/*.config`, and every kernel binary and tarball we give out: GPL-2.0-only
  ([`LICENSE`](LICENSE)), as Linux itself. The patches belong to the authors named in them.
- `keys/`: the public keys of kernel.org's signers, copied from kernel.org.
- Everything else (`build.sh`, `ci/`, `tests/`, `mirror/`, `docs/`, the workflows, the texts): GPL-2.0-only.
  **Waiting for the owner's yes.** This entry is the only place that says it. After the yes, delete everything
  from "Waiting" on. No kernel may go out before: GPLv2 counts the scripts that control the build as source.
