#!/bin/bash
# Print the fix IDs (fixes.txt) a build carries, one per line.
#
#   ci/fixes.sh REPO PATCHES_TXT VERSION
#
# PATCHES_TXT is build.sh's record of applied patches ("sha  name  offsets=N").
# A fix is listed when all of its patches were applied, or when it is
# upstream:V and VERSION >= V. Exit 1 on a malformed line or a patch name that
# is not in patches/.
set -euo pipefail
REPO=$1 APPLIED=$2 VERSION=$3
applied() { awk -v p="$1" '$2 == p {f = 1} END {exit !f}' "$APPLIED"; }
while read -r id rest || [ -n "$id" ]; do   # also a last line that nobody ended
  case "$id" in ''|'#'*) continue ;; esac
  [[ "$id" =~ ^[a-z0-9][a-z0-9-]*$ ]] || { echo "fixes.txt: bad id '$id'" >&2; exit 1; }
  [ -n "$rest" ] || { echo "fixes.txt: $id has nothing after it" >&2; exit 1; }
  case "$rest" in
    upstream:*)
      v=${rest#upstream:}
      [[ "$v" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ ]] || { echo "fixes.txt: $id: bad version '$v'" >&2; exit 1; }
      if dpkg --compare-versions "$VERSION" ge "$v"; then echo "$id"; fi
      ;;
    *)
      all=1
      for p in $rest; do
        [ -f "$REPO/patches/$p" ] || { echo "fixes.txt: $id names missing patch $p" >&2; exit 1; }
        applied "$p" || all=0
      done
      if [ "$all" = 1 ]; then echo "$id"; fi
      ;;
  esac
done < "$REPO/fixes.txt"
