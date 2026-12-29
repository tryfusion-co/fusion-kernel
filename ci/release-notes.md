A Linux kernel for our boxes: the official stable release from kernel.org with the patches in this repo, for the
architecture in the title. It passed a stress run on a real machine; `release-ARCH.env` names the run and the
sha256 of its evidence.

The exact source is beside the packages: `linux-*.tar.xz` as kernel.org published it, with its signature, and
`kernel-build-*.tar` (patches, configs and build scripts). README.md says how to check a download.
