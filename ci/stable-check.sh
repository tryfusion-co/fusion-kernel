#!/bin/bash
# Does the newest point release of our series still take our patches? No build.
#
#   ci/stable-check.sh [--version V] [--releases-json FILE]
#
# Exit codes: 0 the patches apply (or nothing newer than VERSION is out); 2 bad input;
#   3 the series in ci/track is no longer on kernel.org: a person picks the next one;
#   4 download or signature check failed; 10 a patch needs a rebase; 11 a patch is already
#   upstream: drop it; other: build.sh's code.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
BUILD_SH=${BUILD_SH:-$REPO/build.sh}
WORKDIR=${WORKDIR:-$REPO/build/stable-check}
V='' J=''
while [ $# -gt 0 ]; do
  case $1 in
    --version) V=$2; shift 2 ;; --releases-json) J=$2; shift 2 ;;
    *) echo "stable-check: unknown argument $1" >&2; exit 2 ;;
  esac
done
end() { echo "stable-check: $2"; exit "$1"; }
track=$(grep -m1 '^[0-9]' "$REPO/ci/track" || true)
[[ "$track" =~ ^[0-9]+\.[0-9]+$ ]] || end 2 "ci/track must hold one series like 7.3"
if [ -z "$V" ]; then
  if [ -n "$J" ]; then json=$(cat "$J"); else json=$(curl -fsSL --retry 3 https://www.kernel.org/releases.json) || end 4 "cannot read kernel.org's releases.json"; fi
  V=$(printf '%s' "$json" | python3 -I -c '
import json, sys
t = sys.argv[1]
v = [r["version"] for r in json.load(sys.stdin)["releases"] if r.get("moniker") in ("stable", "longterm")
     and not r.get("iseol") and (r["version"] == t or r["version"].startswith(t + "."))]
print(v[0] if v else "")' "$track") || end 2 "releases.json does not parse"
  [ -n "$V" ] || end 3 "series $track is no longer a live series on kernel.org: a person picks the next one (ci/track)"
  have=$(cut -d- -f1 "$REPO/VERSION")
  if [ "$V" = "$have" ]; then end 0 "nothing newer than $have"; fi
  dpkg --compare-versions "$V" gt "$have" || end 2 "kernel.org says $V, older than our $have"
fi
rc=0; "$BUILD_SH" --apply-only --clean --workdir "$WORKDIR" "$V" || rc=$?
case $rc in
  0) end 0 "our patches apply to $V" ;;
  3|4) end 4 "download or signature check failed for $V" ;;
  10) end 10 "a patch does not apply to $V: rebase it" ;;
  11) end 11 "a patch is already in $V: drop it from patches/series" ;;
  *) end "$rc" "build.sh --apply-only failed with $rc" ;;
esac
