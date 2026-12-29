#!/bin/bash
# shellcheck disable=SC2059  # fixes() takes a format
# ci/plan.sh, ci/fixes.sh and ci/stable-check.sh, with fakes for the network.
. "$(dirname "$0")/lib.sh"
# plan.sh
newrepo "$T/r"; P=$T/r/ci/plan.sh; g() { git -C "$T/r" "$@"; }; K=$(cat "$R/VERSION")
ok "$("$P")" "krel=$K" "plan: new name"
g tag "k${K}0-amd64"; ok "$(rc "$P")" 0 "plan: a longer name is another name"
g tag "k$K-arm64"; ok "$(rc "$P")" 1 "plan: one architecture has its tag"
echo 7.3.3-fusion99 > "$T/r/VERSION"; g commit -qam up; ok "$("$P")" krel=7.3.3-fusion99 "plan: next name"
for x in 'x; id' x7.3.3-fusion1 7.3.3-igcfix4 7.3.3-fusion0 7.3-fusion1x; do echo "$x" > "$T/r/VERSION"; ok "$(rc "$P")" 1 "plan: bad name '$x'"; done
echo 7.3.3-fusion99 > "$T/r/VERSION"; mv "$T/r/.git" "$T/nogit"; ok "$(cd / && GIT_CEILING_DIRECTORIES=$T rc "$P")" 128 "plan: tags cannot be read"
# fixes.sh
F=$T/f; mkdir -p "$F/patches"; touch "$F/patches/1.patch" "$F/patches/2.patch"; printf 'x  1.patch  offsets=0\n' > "$F/applied"
fixes() { printf "$1" > "$F/fixes.txt"; "$R/ci/fixes.sh" "$F" "$F/applied" 7.3.11 2>&1 | paste -sd' '; }
ok "$(fixes '# note\n\na 1.patch\nb 1.patch 2.patch\nc upstream:7.3.11\nd upstream:7.3.12\n')" "a c" "fixes: what this build carries"
ok "$(fixes 'a 1.patch\nc upstream:7.3')" "a c" "fixes: a last line that nobody ended"
ok "$(fixes 'a 3.patch\n')" "fixes.txt: a names missing patch 3.patch" "fixes: a patch that is not there"
ok "$(fixes 'A 1.patch\n')" "fixes.txt: bad id 'A'" "fixes: a bad name"
# stable-check.sh
S=$R/ci/stable-check.sh; have=$(cut -d- -f1 "$R/VERSION")
printf '#!/bin/bash\necho "$*" >> %q\nexit ${FAKE_RC:-0}\n' "$T/calls" > "$T/build.sh"; chmod +x "$T/build.sh"
export BUILD_SH=$T/build.sh WORKDIR=$T/w
rel() { printf '{"releases":[{"moniker":"mainline","version":"7.4-rc3","iseol":false},{"moniker":"stable","version":"%s","iseol":%s}]}' "$1" "${2:-false}" > "$T/j"; }
sc() { : > "$T/calls"; rc "$S" --releases-json "$T/j"; }
rel 7.3.99; ok "$(sc)" 0 "stable: applies"; ok "$(cat "$T/calls")" "--apply-only --clean --workdir $T/w 7.3.99" "stable: what it runs"
for x in 10 11 4; do ok "$(FAKE_RC=$x sc)" $x "stable: exit $x"; done
ok "$(FAKE_RC=3 sc)" 4 "stable: download failed"
rel "$have"; ok "$(FAKE_RC=1 sc)" 0 "stable: nothing newer"
rel 7.3.0; ok "$(sc)" 2 "stable: older than ours"
rel 7.3.99 true; ok "$(sc)" 3 "stable: series ended"
echo '{' > "$T/j"; ok "$(sc)" 2 "stable: bad answer"
end
