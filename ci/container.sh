#!/bin/bash
# Run build.sh in the pinned toolchain image (ci/Dockerfile). Needs docker.
#
#   ci/container.sh [build.sh options]      output in ./build
#   ci/container.sh --run COMMAND...         another command in the same image
#
# DOCKER_ARGS: extra docker run arguments (CPU and memory limits, a ccache volume).
# KERNEL_CCACHE: a directory for the compiler cache (default: no cache).
# The tree is mounted at /src in every build, so paths do not differ between machines.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
tag=kernel-build:$(sha256sum "$REPO/ci/Dockerfile" | cut -c1-16)
docker image inspect "$tag" >/dev/null 2>&1 || docker build --network host -t "$tag" - < "$REPO/ci/Dockerfile"
mkdir -p "$REPO/build"
if [ "${1:-}" = --run ]; then shift; else set -- ./build.sh "$@"; fi
cache=()
if [ -n "${KERNEL_CCACHE:-}" ]; then
  mkdir -p "$KERNEL_CCACHE"
  cache=(-v "$(realpath "$KERNEL_CCACHE"):/ccache" -e CCACHE_DIR=/ccache -e CCACHE_MAXSIZE=4G -e CCACHE_NOHASHDIR=1
         -e PATH=/usr/lib/ccache:/usr/sbin:/usr/bin:/sbin:/bin)
fi
# shellcheck disable=SC2086  # DOCKER_ARGS is a word list
exec docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0=/src \
  -v "$REPO:/src:ro" -v "$REPO/build:/src/build" -w /src ${cache[@]+"${cache[@]}"} ${DOCKER_ARGS:-} "$tag" "$@"
