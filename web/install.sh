#!/bin/bash
# Put the mirror's page in a folder, with ghostty-web at the pinned version. Run it again to update.
#   web/install.sh [FOLDER]        default: /srv/kernel-web
set -euo pipefail
V=0.4.0
SHA256=90bf473b6c7f43ab5e52ee98d8295e04fb1c6b07b928e9795489df1e8cb8802e
here=$(cd "$(dirname "$0")" && pwd)
to=${1:-/srv/kernel-web}
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
curl -fsSL --max-time 120 -o "$T/lib.tgz" "https://registry.npmjs.org/ghostty-web/-/ghostty-web-$V.tgz"
echo "$SHA256  $T/lib.tgz" | sha256sum -c --quiet
tar -xzf "$T/lib.tgz" -C "$T"
rm "$T"/package/dist/*.umd.cjs "$T"/package/dist/*.wasm "$T"/package/dist/*.ts   # the page asks for none of these
lib=$to/static/ghostty-web-$V
mkdir -p "$lib"
put() { install -m 644 "$1" "$2.new" && mv -f "$2.new" "$2"; }   # a visitor sees the old file or the new one
for f in "$T"/package/dist/*; do put "$f" "$lib/${f##*/}"; done
put "$T/package/ghostty-vt.wasm" "$lib/ghostty-vt.wasm"
put "$T/package/LICENSE" "$lib/LICENSE"
# Our own files go in a folder named after what is in them, so that no cache mixes old and new ones.
mine=(shell.js line.js page.js page.css)
own=$(cd "$here" && cat "${mine[@]}" | sha256sum | cut -c1-12)
mkdir -p "$to/static/$own"
for f in "${mine[@]}"; do put "$here/$f" "$to/static/$own/$f"; done
sed "s|/_web/VERSION/|/_web/$own/|" "$here/listing.html" > "$T/listing.html"
put "$T/listing.html" "$to/listing.html"   # last: it names all the others
echo "web: installed in $to"
