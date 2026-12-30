#!/bin/bash
# The build on a GitHub-hosted runner: make room, build in the container, collect what it gives out.
#   ci/runner-build.sh OUT_DIR       for the architecture of the runner
set -euo pipefail
cd "$(dirname "$0")/.."
# The build tree needs more than the 14 GB GitHub promises. These come with the runner image and
# nothing here uses them.
sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /usr/local/.ghcup /opt/hostedtoolcache/CodeQL &
rm_pid=$!
df -h / | tail -1
wait "$rm_pid"; df -h / | tail -1
time ci/container.sh --jobs "$(nproc)"
df -h / | tail -1
V=$(cut -d- -f1 VERSION)
du -sm build | cut -f1 | sed 's/$/ MB in the build tree/'
ci/container.sh --run tests/build-gates.sh "build/$V"
ci/container.sh --run tests/igc-rings.sh "build/$V/linux-$V"
ci/make-candidate.sh "build/$V" "$1"
