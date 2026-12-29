#!/bin/bash
# Build our kernel from one official stable release of Linux.
#
#   ./build.sh [options] [VERSION]        default: the release named in ./VERSION
#
# Options:
#   --rev N         our revision, gives the release name VERSION-fusionN (default 1)
#   --localversion S  use VERSION S as the release name instead, e.g. -igcfix4 (to rebuild an
#                   older release under its own name)
#   --workdir DIR   where downloads and the tree go (default ./build); one subdir per version
#   --jobs N        make -j (default nproc)
#   --apply-only    stop after the patches apply (no config, no build)
#   --no-debug      build without debug info and BTF (faster, less disk; not a release build)
#   --dbg           also make the -dbg package (many GB)
#   --arch A        amd64 or arm64; must be this machine's own (default). There is no cross build.
#   --clean         remove an existing tree for this version first
#   --epoch N       SOURCE_DATE_EPOCH for the build (default: time of the last commit)
#
# Steps:
#   1. download linux-VERSION.tar.xz, linux-VERSION.tar.sign and sha256sums.asc from kernel.org;
#   2. verify sha256sums.asc against the pinned checksum key and the tarball's sha256 against it;
#   3. verify the tarball signature (over the uncompressed tar) against the pinned release keys;
#   4. extract and apply patches/series in order with patch --fuzz=0; any failed hunk stops it;
#   5. config/ARCH.config + release name + olddefconfig (new symbols go to new-symbols.txt);
#   6. build the Debian packages (what make bindeb-pkg does, with a fixed changelog date);
#      print and record the hashes, the igc build id and the fixes (fixes.txt) in build-info-KREL.txt.
#
# The kernel makes a new key to sign its modules. It is written to memory (/dev/shm), not into the tree,
# and goes when this script ends; when the container is killed, its memory goes with it.
#
# Keys: keys/*.asc, fingerprints pinned in keys/FINGERPRINTS, in a temporary keyring.
#
# Exit codes: 0 ok; 2 usage; 3 download; 4 checksum/signature; 10 a patch does not apply;
#             11 a patch looks already applied (upstream took it: drop it from the series);
#             12 config; 13 build; 14 igc build id or fixes.txt.
#
# Needs the packages listed in ci/Dockerfile. Disk and time: see README.md.
set -euo pipefail
REPO=$(cd "$(dirname "$0")" && pwd)
REV=1; WORKROOT=$REPO/build; JOBS=$(nproc); APPLY_ONLY=0; NO_DEBUG=0; CLEAN=0; EPOCH=; DBG=0; LOCALVERSION=
HOST_ARCH=$(dpkg --print-architecture); ARCH_WANTED=$HOST_ARCH
usage() { sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 2; }
while [ $# -gt 0 ]; do
  case "$1" in
    --rev) REV=$2; shift 2 ;;
    --localversion) LOCALVERSION=$2; shift 2 ;;
    --dbg) DBG=1; shift ;;
    --workdir) WORKROOT=$2; shift 2 ;;
    --jobs) JOBS=$2; shift 2 ;;
    --apply-only) APPLY_ONLY=1; shift ;;
    --no-debug) NO_DEBUG=1; shift ;;
    --clean) CLEAN=1; shift ;;
    --arch) ARCH_WANTED=$2; shift 2 ;;
    --epoch) EPOCH=$2; shift 2 ;;
    -h|--help) usage ;;
    -*) echo "unknown option $1" >&2; usage ;;
    *) break ;;
  esac
done
V=${1:-}
if [ -z "$V" ]; then
  V=$(cat "$REPO/VERSION")
  [[ "$V" =~ ^([0-9.]+)-fusion([1-9][0-9]*)$ ]] || { echo "VERSION must say like 7.3.3-fusion1, has '$V'" >&2; exit 2; }
  V=${BASH_REMATCH[1]} REV=${BASH_REMATCH[2]}
fi
[[ "$V" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ ]] || { echo "bad version '$V'" >&2; exit 2; }
[[ "$REV" =~ ^[0-9]+$ ]] || { echo "bad --rev '$REV'" >&2; exit 2; }
DARCH=$ARCH_WANTED   # not named ARCH: the kernel's make reads that one
[[ "$DARCH" =~ ^(amd64|arm64)$ ]] || { echo "no config for architecture '$DARCH'" >&2; exit 2; }
[ "$APPLY_ONLY" = 1 ] || [ "$DARCH" = "$HOST_ARCH" ] || { echo "this machine is $HOST_ARCH: build $DARCH on a $DARCH machine" >&2; exit 2; }
if [ -z "$EPOCH" ]; then
  EPOCH=$(git -C "$REPO" log -1 --format=%ct 2>/dev/null || true)
fi
[[ "$EPOCH" =~ ^[0-9]+$ ]] || { echo "no --epoch and no git history to take it from" >&2; exit 2; }
# Everything that leaks the build machine or the clock into the output is pinned here.
export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=$EPOCH
export KBUILD_BUILD_USER=fusion KBUILD_BUILD_HOST=build
KBUILD_BUILD_TIMESTAMP=$(date -u -d "@$EPOCH"); export KBUILD_BUILD_TIMESTAMP
export DEBFULLNAME="Fusion kernel build" DEBEMAIL=kernel@tryfusion.co
umask 022
LOCALVERSION=${LOCALVERSION:--fusion$REV}
[[ "$LOCALVERSION" =~ ^-[a-z][a-z0-9]*$ ]] || { echo "bad --localversion '$LOCALVERSION'" >&2; exit 2; }
PKGV=$V$LOCALVERSION
KREL=$V$LOCALVERSION
MAJOR=${V%%.*}
BASE=https://cdn.kernel.org/pub/linux/kernel/v$MAJOR.x
W=$(realpath -m "$WORKROOT/$V"); mkdir -p "$W"
log() { echo "[build $(date +%T)] $*"; }
fail() { local rc=$1; shift; log "FAILED: $*"; exit "$rc"; }

# 1. Download (kept between runs; always re-verified)
cd "$W"
for f in "linux-$V.tar.xz" "linux-$V.tar.sign" sha256sums.asc; do
  if [ "$f" = sha256sums.asc ] || [ ! -s "$f" ]; then
    log "fetch $BASE/$f"
    curl -fsSL --retry 3 -o "$f.part" "$BASE/$f" || fail 3 "download $f"
    mv "$f.part" "$f"
  fi
done

# 2-3. Verify with a throwaway keyring holding only the pinned keys
GNUPGHOME=$(mktemp -d); export GNUPGHOME
T=$W/linux-$V
KEYDIR=
trap 'rm -rf "$GNUPGHOME" ${KEYDIR:+"$KEYDIR"}' EXIT   # only what this run made
gpg --batch --quiet --import "$REPO"/keys/*.asc 2>keys.log || { cat keys.log; fail 4 "cannot import keys/*.asc (is gpg-agent installed?)"; }
pinned() { awk -v r="$1" '$1 == r {print $2}' "$REPO/keys/FINGERPRINTS"; }
# signer_ok ROLE STATUSFILE: a VALIDSIG whose primary key fingerprint is pinned for ROLE
signer_ok() {
  local fpr
  fpr=$(awk '$2 == "VALIDSIG" {print $NF}' "$2" | head -1)
  [ -n "$fpr" ] && pinned "$1" | grep -qx "$fpr" && echo "$fpr"
}
gpg --batch --status-file sums.status --output sha256sums.txt --yes --decrypt sha256sums.asc 2>/dev/null \
  || fail 4 "sha256sums.asc: bad signature"
F=$(signer_ok checksums sums.status) || fail 4 "sha256sums.asc not signed by a pinned checksum key"
log "sha256sums.asc: good signature, key $F"
WANT=$(awk -v f="linux-$V.tar.xz" '$2 == f {print $1}' sha256sums.txt)
[ -n "$WANT" ] || fail 4 "linux-$V.tar.xz not listed in sha256sums.asc"
GOT=$(sha256sum "linux-$V.tar.xz" | cut -d' ' -f1)
[ "$GOT" = "$WANT" ] || fail 4 "linux-$V.tar.xz sha256 $GOT, expected $WANT"
log "linux-$V.tar.xz sha256 $GOT matches"
xz -cd "linux-$V.tar.xz" | gpg --batch --status-file tar.status --verify "linux-$V.tar.sign" - 2>/dev/null \
  || fail 4 "linux-$V.tar.sign: bad signature"
F=$(signer_ok tarball tar.status) || fail 4 "tarball not signed by a pinned release key"
log "linux-$V.tar: good signature, key $F"

# 4. Extract and apply the series
if [ -e "$T" ]; then
  [ "$CLEAN" = 1 ] || fail 2 "$T exists; use --clean to rebuild from scratch"
  log "removing old tree $T"; rm -rf "${T:?}"
fi
log "extract"
tar -xf "linux-$V.tar.xz"
cd "$T"
: > "$W/patches.txt"
while read -r p || [ -n "$p" ]; do   # also a last line that nobody ended
  case "$p" in ''|'#'*) continue ;; esac
  P=$REPO/patches/$p
  [ -f "$P" ] || fail 10 "patches/series lists missing $p"
  if ! out=$(patch -p1 --batch --forward --fuzz=0 --dry-run < "$P" 2>&1); then
    echo "$out"
    if echo "$out" | grep -q "Reversed (or previously applied) patch detected"; then
      fail 11 "$p looks already applied in $V: if upstream took it, drop it from patches/series"
    fi
    fail 10 "$p does not apply to $V (rebase needed; see README.md)"
  fi
  patch -p1 --batch --forward --fuzz=0 --no-backup-if-mismatch < "$P" > /dev/null
  offs=$(echo "$out" | grep -c "with offset" || true)
  if [ "$offs" -gt 0 ]; then log "applied $p ($offs hunks at an offset)"; else log "applied $p"; fi
  echo "$(sha256sum "$P" | cut -d' ' -f1)  $p  offsets=$offs" >> "$W/patches.txt"
done < "$REPO/patches/series"
[ "$APPLY_ONLY" = 1 ] && { log "series applies cleanly to $V (--apply-only)"; exit 0; }

# 5. Config
cp "$REPO/config/$DARCH.config" .config
./scripts/config --set-str LOCALVERSION "$LOCALVERSION" --disable LOCALVERSION_AUTO \
  --set-str SYSTEM_TRUSTED_KEYS "" --set-str SYSTEM_REVOCATION_KEYS "" \
  --set-str BUILD_SALT "$KREL"
if [ "$NO_DEBUG" = 1 ]; then
  ./scripts/config --disable DEBUG_INFO --disable DEBUG_INFO_DWARF5 --disable DEBUG_INFO_DWARF4 \
    --disable DEBUG_INFO_DWARF_TOOLCHAIN_DEFAULT --disable DEBUG_INFO_BTF --enable DEBUG_INFO_NONE
fi
# The kernel's own rule writes its new key through this link.
grep -qx 'CONFIG_MODULE_SIG_KEY="certs/signing_key.pem"' .config || fail 12 "CONFIG_MODULE_SIG_KEY is not the kernel's default"
KEYDIR=$(mktemp -d /dev/shm/kernel-key.XXXXXX) || fail 13 "no /dev/shm for the module key"
ln -s "$KEYDIR/key.pem" certs/signing_key.pem
make -s listnewconfig > "$W/new-symbols.txt" 2>/dev/null || fail 12 "listnewconfig"
make -s olddefconfig || fail 12 "olddefconfig"
grep -q "^CONFIG_IGC=m" .config || fail 12 "CONFIG_IGC is not =m after olddefconfig"
cp .config "$W/config-$KREL"
log "config: $(wc -l < "$W/new-symbols.txt") new symbols since $DARCH.config (new-symbols.txt), saved config-$KREL"

# 6. Build. This is "make bindeb-pkg" (scripts/Makefile.package) split in two, so the changelog date (which ends up in
# the packages) can be pinned. Prefix maps keep the tree path out of the debug info.
log "make -j$JOBS packages ($KREL, SOURCE_DATE_EPOCH=$EPOCH)"
export KDEB_PKGVERSION="$PKGV" KDEB_CHANGELOG_DIST=trixie
# HOSTCFLAGS: objtool in the headers package keeps its debug info.
export KCFLAGS="-ffile-prefix-map=$T/=" KAFLAGS="-ffile-prefix-map=$T/=" HOSTCFLAGS="-ffile-prefix-map=$T/="
export KBUILD_VERBOSE=0
# The image keeps BTF either way; the -dbg package only adds DWARF for crash analysis.
[ "$DBG" = 1 ] || export DEB_BUILD_PROFILES=pkg.linux-upstream.nokerneldbg
{
  make include/config/kernel.release &&
  make run-command KBUILD_RUN_COMMAND='$(srctree)/scripts/package/mkdebian' &&
  sed -i "s/^ -- \(.*>\)  .*$/ -- \1  $(date -u -R -d "@$EPOCH")/" debian/changelog &&
  dpkg-buildpackage --build=binary --no-pre-clean --unsigned-changes \
    -R"make -f debian/rules" -j"$JOBS" -a"$(cat debian/arch)" --no-check-builddeps
} > "$W/build.log" 2>&1 \
  || { tail -40 "$W/build.log"; fail 13 "package build (see $W/build.log)"; }

[ -s "$KEYDIR/key.pem" ] && [ -L certs/signing_key.pem ] || fail 13 "the module key is not where it should be"

# 6b. What the approval needs to know: which fixes this build carries, and for which igc binary.
FIXES=$("$REPO/ci/fixes.sh" "$REPO" "$W/patches.txt" "$V" | paste -sd' ') || fail 14 "fixes.txt"
IGC_BUILD_ID=$("$REPO/ci/igc-build-id.sh" "$T/drivers/net/ethernet/intel/igc/igc.ko") || fail 14 "igc module has no build id"

cd "$W"
KO=$T/drivers/net/ethernet/intel/igc/igc.ko
MODINFO=$(command -v modinfo || echo /sbin/modinfo)
{
  echo "kernel        $KREL"
  echo "architecture  $DARCH"
  echo "tarball       linux-$V.tar.xz sha256 $GOT"
  echo "repo commit   $(git -C "$REPO" rev-parse --verify -q HEAD || echo unknown)$([ -z "$(git -C "$REPO" status --porcelain 2>&1)" ] || echo ' (dirty)')"
  echo "epoch         $EPOCH ($(date -u -d "@$EPOCH" +%FT%TZ))"
  echo "compiler      $(gcc --version | head -1)"
  echo "binutils      $(ld --version | head -1)"
  echo "pahole        $(pahole --version 2>/dev/null || echo none)"
  echo "rustc         $(rustc --version 2>/dev/null || echo none)"
  echo "dpkg          $(dpkg-deb --version | head -1)"
  echo "module key    made for this build, gone with it"
  echo "config sha256 $(sha256sum "config-$KREL" | cut -d' ' -f1)"
  echo "igc.ko        $(sha256sum "$KO" | cut -d' ' -f1)  vermagic: $("$MODINFO" -F vermagic "$KO")"
  echo "igc build id  $IGC_BUILD_ID"
  echo "fixes         ${FIXES:-none}"
  echo "patches:"; sed 's/^/  /' patches.txt
} > "build-info-$KREL.txt"
sha256sum ./*_"${PKGV}_$DARCH".deb > "SHA256SUMS-$KREL"
cat "build-info-$KREL.txt"
echo "artifacts:"; cat "SHA256SUMS-$KREL"
log "done: $W"
