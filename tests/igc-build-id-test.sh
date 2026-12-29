#!/bin/bash
# Tests for ci/igc-build-id.sh.
#   tests/igc-build-id-test.sh
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
S=$HERE/../ci/igc-build-id.sh
PASS=0 FAIL=0
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
ok() { if [ "$1" = "$2" ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); echo "FAIL $3: got '$1', want '$2'"; fi; }
echo 'int f(void){return 1;}' > "$T/m.c"
cc -c -o "$T/m.o" "$T/m.c"
ld -r --build-id=0x18a17ee3de1025c389ac8e4f41f3b1bc5ed9cb82 -o "$T/m.ko" "$T/m.o"
ok "$("$S" "$T/m.ko")" 18a17ee3de1025c389ac8e4f41f3b1bc5ed9cb82 plain
xz -k "$T/m.ko"; ok "$("$S" "$T/m.ko.xz")" 18a17ee3de1025c389ac8e4f41f3b1bc5ed9cb82 xz
if command -v zstd >/dev/null; then zstd -q -k "$T/m.ko"; ok "$("$S" "$T/m.ko.zst")" 18a17ee3de1025c389ac8e4f41f3b1bc5ed9cb82 zst; fi
ld -r --build-id=none -o "$T/n.ko" "$T/m.o"
"$S" "$T/n.ko" >/dev/null 2>&1; ok $? 1 no-build-id
echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
