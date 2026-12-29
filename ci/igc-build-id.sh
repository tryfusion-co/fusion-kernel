#!/bin/bash
# Print the GNU build id (lowercase hex) of a kernel module, the value the
# fixes marker carries as igc_build_id= and box software compares with the loaded
# module (/sys/module/igc/notes/.note.gnu.build-id).
#
#   ci/igc-build-id.sh MODULE.ko[.xz|.zst|.gz]
#
# Exit 1 if the module has no build id: a marker that cannot name the module
# must not be built.
set -euo pipefail
ko=$1
tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT
case "$ko" in
  *.xz) xz -dc "$ko" > "$tmp" ;;
  *.zst) zstd -dcq "$ko" > "$tmp" ;;
  *.gz) gzip -dc "$ko" > "$tmp" ;;
  *) cat "$ko" > "$tmp" ;;
esac
id=$(LC_ALL=C readelf -n "$tmp" | sed -n 's/^ *Build ID: *\([0-9a-f]\+\)$/\1/p' | head -1)
[ -n "$id" ] || { echo "$ko: no GNU build id" >&2; exit 1; }
echo "$id"
