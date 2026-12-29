#!/bin/bash
# May VERSION be built? Prints krel=NAME (a GitHub output line).
#
#   ci/plan.sh        in a clone with all tags
#
# A build starts when VERSION changes on main, or by hand. The owner's first tag, k<NAME>-<ARCH>, uses the name
# up: no new build of either architecture under it.
set -euo pipefail
cd "$(dirname "$0")/.."
K=$(cat VERSION)
[[ "$K" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?-fusion[1-9][0-9]*$ ]] || { echo "plan: VERSION has '$K', want like 7.3.11-fusion1" >&2; exit 1; }
tags=$(git tag -l "k$K-*")
[ -z "$tags" ] || { echo "plan: $K has a tag already: raise the number in VERSION" >&2; exit 1; }
echo "krel=$K"
