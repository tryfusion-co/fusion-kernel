#!/bin/bash
# ci/check-public.py: clean on this tree, red on each kind of slip.
. "$(dirname "$0")/lib.sh"
newrepo "$T/r"; C=$T/r/ci/check-public.py
ok "$(rc python3 -I "$C")" 0 "this tree is clean"
git -C "$T/r" -c user.email="jane@""example.org" commit -q --allow-empty -m x; ok "$(rc python3 -I "$C")" 1 "address of a committer"
ok "$(grep -c "author or committer" "$T/out")" 1 "says which"; git -C "$T/r" reset -q --hard HEAD~1
slip() { # slip NAME PATH TEXT
  mkdir -p "$(dirname "$T/r/$2")"; printf '%s\n' "$3" >> "$T/r/$2"; git -C "$T/r" add -Af
  ok "$(rc python3 -I "$C")" 1 "$1"
  ok "$(grep -c "^$2" "$T/out" | sed 's/[1-9][0-9]*/yes/')" yes "$1: names the file"
  git -C "$T/r" reset -q --hard
}
D=-----
slip "private key" README.md "${D}BEGIN PRIVATE KEY$D"
slip "RSA key" ci/x "${D}BEGIN RSA PRIVATE KEY$D"
slip "PGP secret key" keys/x.asc "${D}BEGIN PGP PRIVATE KEY BLOCK$D"
slip "GitHub token" README.md "ghp_$(printf 'a%.0s' {1..36})"
slip "secret value" ci/x "AWS_SECRET_ACCESS_KEY=$(printf 'Ab1/%.0s' {1..10})"
slip "private address" README.md "ssh 10.20.""30.40"
slip "public address" README.md "at 100.64.""1.2:22"
slip "IPv6 address" README.md "at fd00:12::""34"
slip "MAC address" README.md "00:1b:21:""aa:bb:cc"
slip "e-mail" README.md "ask jane.doe@""example.org"
slip "author outside the patches" README.md "$(grep -m1 -h '^From: ' "$R"/patches/*.patch)"
slip "host name" README.md "on buildbox.""local"
slip "home directory" README.md "in /home/""jane/x"
slip "ticket" README.md "see FUS-""12"
slip "pem file" ci/k.pem x
slip "evidence" results/1/log.txt x
slip "draft" doc/draft-1.txt x
python3 -I "$C" --hash plantedword planted-box-07 >> "$T/r/ci/private-words.sha256"; git -C "$T/r" commit -qam words
slip "private word" README.md "the PlantedWord box"
slip "word with an accent" README.md "Plantedwórd"
slip "word with hyphens" README.md "on planted-box-07-eth0"
slip "word in a file name" ci/plantedword.txt x
printf 'a\0b' > "$T/r/ci/blob"; git -C "$T/r" add -A; ok "$(rc python3 -I "$C")" 1 "binary file"; git -C "$T/r" reset -q --hard
git -C "$T/r" reset -q --hard HEAD~1; ok "$(rc python3 -I "$C")" 0 "clean again"
: > "$T/r/ci/private-words.sha256"; ok "$(rc python3 -I "$C")" 2 "an empty word list is an error"
end
