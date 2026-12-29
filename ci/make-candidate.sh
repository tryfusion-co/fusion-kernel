#!/bin/bash
# Collect what one build gives out (ci/kit.py has the names).
#
#   ci/make-candidate.sh BUILD_DIR OUT_DIR       BUILD_DIR is build.sh's build/VERSION
#
# The job that signs adds this repo's own source, counts the files and makes the list. This refuses when
# a private key is in anything it would give out, and when it could not look.
set -euo pipefail
umask 022
REPO=$(cd "$(dirname "$0")/.." && pwd)
B=$(realpath "$1") OUT=$2
die() { echo "make-candidate: $*" >&2; exit 1; }
infos=("$B"/build-info-*.txt); [ "${#infos[@]}" = 1 ] && [ -f "${infos[0]}" ] || die "want one build-info file, have: ${infos[*]}"
info=${infos[0]}
get() { awk -v k="$1" 'index($0, k "  ") == 1 {sub(k "  *", ""); print; n++} END {exit n != 1}' "$info" || die "$info has no '$1', or two"; }
# One assignment a line: only then does a failed get stop the script.
K=$(get kernel)
A=$(get architecture)
of=$(get "repo commit")
epoch=$(get epoch)
igc=$(get "igc build id")
fixes=$(get fixes)
COMMIT=$(git -C "$REPO" rev-parse HEAD)
V=${K%%-*}
[ "$of" = "$COMMIT" ] || die "the build is not of commit $COMMIT with a clean tree"
mkdir -p "$OUT"; [ -z "$(ls -A "$OUT")" ] || die "$OUT is not empty"
OUT=$(realpath "$OUT")
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
for p in image headers; do
  f=linux-$p-${K}_${K}_$A.deb; cp "$B/$f" "$OUT/"
  is=$(dpkg-deb -f "$OUT/$f" Architecture); [ "$is" = "$A" ] || die "$f is for $is, not for $A"
  dpkg-deb -R "$OUT/$f" "$W/$p"
done
cp "$B/linux-$V.tar.xz" "$B/linux-$V.tar.sign" "$OUT/"
cp "$B/config-$K" "$OUT/config-$K-$A"; cp "$info" "$OUT/build-info-$K-$A.txt"
printf '%s\n' "ARCH=$A" "KREL=$K" "COMMIT=$COMMIT" "EPOCH=${epoch%% *}" "IGC_BUILD_ID=$igc" "FIXES=$fixes" > "$OUT/candidate-$A.env"
# build.sh keeps the module key outside the tree. Prove that no copy got out or stayed.
rc=0; grep -rlaE 'BEGIN [A-Z ]*PRIVATE KEY-{5}' "$W" "$OUT"/*.env "$OUT"/*.txt "$OUT"/config-* || rc=$?
[ "$rc" = 1 ] || die "a private key in the files above, or grep could not read all (code $rc)"
left=$(find "$B" ! -type l \( -name signing_key.pem -o -name '*signing-key*.pem' \)) || die "cannot search $B"
[ -z "$left" ] || die "a module key is in the build tree: $left"
echo "make-candidate: $K $A in $OUT"
