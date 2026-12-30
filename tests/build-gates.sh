#!/bin/bash
# build.sh stops on a bad download, a wrong key and a patch that does not fit. Needs the real
# tarball, so it runs after a build (ci/runner-build.sh), in the build container:
#
#   tests/build-gates.sh DIR       DIR holds linux-VERSION.tar.xz and .tar.sign
. "$(dirname "$0")/lib.sh"
D=$(realpath "$1"); V=$(cut -d- -f1 "$R/VERSION")
gate() { # gate WANT_RC NAME TEXT-IN-LOG ; the copy to run is $T/N/r, its work dir $T/N/w
  local n=$1$RANDOM; n=$T/$n; newrepo "$n/r"; mkdir -p "$n/w/$V"
  ln "$D/linux-$V.tar.xz" "$D/linux-$V.tar.sign" "$n/w/$V/" 2>/dev/null || cp "$D/linux-$V.tar.xz" "$D/linux-$V.tar.sign" "$n/w/$V/"
  N=$n; "$4"
  ok "$("$n/r/build.sh" --apply-only --workdir "$n/w" "$V" > "$n/log" 2>&1; echo $?)" "$1" "$2"
  [ "$4" != theirs ] || ok "$(cat "$n/w/$V/linux-$V/certs/signing_key.pem")" mine "$2: its key is still there"
  ok "$(grep -cE "$3" "$n/log" | sed 's/[1-9][0-9]*/yes/')" yes "$2: says why"; rm -rf "$n"
}
none() { :; }
bad_tar() { cp --remove-destination "$D/linux-$V.tar.xz" "$N/w/$V/"; printf x >> "$N/w/$V/linux-$V.tar.xz"; }
bad_sig() { rm "$N/w/$V/linux-$V.tar.sign"; echo x > "$N/w/$V/linux-$V.tar.sign"; }
no_sum_key() { sed -i '/^checksums/s/B8868C80/00000000/' "$N/r/keys/FINGERPRINTS"; }
no_tar_key() { sed -i '/^tarball/s/647F2865/00000000/' "$N/r/keys/FINGERPRINTS"; }
twice() { printf %s "$(tail -1 "$N/r/patches/series")" >> "$N/r/patches/series"; }   # the last one, on a line that nobody ended
theirs() { mkdir -p "$N/w/$V/linux-$V/certs"; echo mine > "$N/w/$V/linux-$V/certs/signing_key.pem"; }
misfit() { sed -i 's/need_update = !!adapter/need_update = !adapter/' "$N/r/patches/"0001-*.patch; }
{ gate 0 "good" "patches apply|series applies" none; gate 2 "a tree of another run" "use --clean" theirs; end; } > "$T.1" 2>&1 & a=$!
{ gate 4 "changed tarball" "sha256" bad_tar; gate 4 "checksum key not pinned" "pinned checksum key" no_sum_key; end; } > "$T.2" 2>&1 & b=$!
{ gate 4 "bad tarball signature" "bad signature" bad_sig; gate 10 "a patch that does not fit" "does not apply" misfit; end; } > "$T.3" 2>&1 & c=$!
{ gate 4 "release key not pinned" "pinned release key" no_tar_key; gate 11 "a patch already applied" "already applied" twice; end; } > "$T.4" 2>&1 & d=$!
rc=0; for p in $a $b $c $d; do wait "$p" || rc=1; done
cat "$T".[1-4]; rm -f "$T".[1-4]; exit $rc
