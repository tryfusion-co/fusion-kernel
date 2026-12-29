#!/bin/bash
# Every quick check, in parallel: what must stay private, the workflow rules, the script tests.
set -uo pipefail
cd "$(dirname "$0")/.." || exit
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
python3 -I ci/check-public.py > "$T/check-public" 2>&1 & p=("$! check-public")
for t in tests/*-test.*; do n=${t##*/}; "$t" > "$T/$n" 2>&1 & p+=("$! $n"); done
rc=0
for x in "${p[@]}"; do
  if wait "${x%% *}"; then echo "ok   ${x#* }: $(tail -1 "$T/${x#* }")"; else rc=1; echo "FAIL ${x#* }:"; cat "$T/${x#* }"; fi
done
exit $rc
