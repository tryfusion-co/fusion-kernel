#!/bin/bash
# Download the pinned cosign to the path given. The boxes pin the same version and hash.
set -euo pipefail
V=v3.1.3 SHA=4629c757b7618056f8ddd7e2625ae9fdd94c0372a65049520bc7d9df9efc7f71
curl -fsSL --retry 3 -o "$1" "https://github.com/sigstore/cosign/releases/download/$V/cosign-linux-amd64"
echo "$SHA  $1" | sha256sum -c --quiet
chmod +x "$1"
