# Kernel configs

One file per architecture, named as Debian names it. `build.sh` sets the release name, clears
`SYSTEM_TRUSTED_KEYS` and `SYSTEM_REVOCATION_KEYS` (Debian's point into Debian's own tree) and sets
`BUILD_SALT` to the release name.

| File | Comes from |
|---|---|
| `amd64.config` | Debian's stock amd64 config (trixie-backports 7.1.3), through `make olddefconfig` on Linux 7.3.3 |
| `arm64.config` | Debian's stock arm64 config (trixie-backports 7.3.4, 4K pages), the same way, plus the change below |

Settings that matter on both:

- `CONFIG_IGC=m`: the driver our patches change is a module.
- `CONFIG_DEBUG_INFO_BTF=y`: BPF programs need the kernel's type information.
- `CONFIG_MODULE_SIG_ALL=y`, `CONFIG_MODULE_SIG_FORCE` off: see "The module key" in the main README.

For a new stable release `build.sh` runs `olddefconfig` and writes the symbols that release added to
`build/VERSION/new-symbols.txt`. Read that file. When a default is wrong for us, set the symbol in the
config and say why below.

## Local changes

- `arm64.config`: `CONFIG_MODULE_SIG_ALL=y`. Debian signs its modules in a later step; we sign in the build.
