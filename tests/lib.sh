# shellcheck shell=bash
# Shared by the tests: ok GOT WANT NAME; end prints the count and sets the exit code.
PASS=0 FAIL=0
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
R=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
export LC_ALL=C
ok() { if [ "$1" = "$2" ]; then PASS=$((PASS + 1)); else FAIL=$((FAIL + 1)); echo "FAIL $3: got '$1', want '$2'"; fi; }
rc() { "$@" > "$T/out" 2>&1; echo $?; }
end() { echo "$PASS passed, $FAIL failed"; [ "$FAIL" = 0 ] && [ "$PASS" -gt 0 ]; }
newrepo() { # newrepo DIR: a git repo holding a copy of this tree's files
  mkdir -p "$1"; (cd "$R" && git ls-files -z | tar --null -T - -cf -) | tar -C "$1" -xf -
  git -C "$1" init -q -b main; git -C "$1" config user.name t; git -C "$1" config user.email kernel@tryfusion.co
  git -C "$1" add -A; git -C "$1" commit -qm base
}
