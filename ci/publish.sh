#!/bin/bash
# Make the release k<KREL>-<ARCH>: one tag, one architecture, made once and never changed.
#
#   ci/publish.sh DIR KREL ARCH      DIR: the approved kit; needs GH_TOKEN, GITHUB_REPOSITORY, COSIGN
#
# All files go into a new draft, which only people who may write here can see. It becomes public when GitHub
# shows every file with our sha256. An answer that gets lost decides nothing: the state of the release does.
# This deletes nothing. It may stop anywhere and run again: a public release must be this very kit, or it
# stops; a draft of a dead run stays, and a maintainer may delete it by hand.
set -euo pipefail
D=$1 K=$2 A=$3 T=k$2-$3 R=$GITHUB_REPOSITORY; HERE=$(cd "$(dirname "$0")" && pwd); GH=${GH:-gh}
export LC_ALL=C
die() { echo "publish: $*" >&2; exit 1; }
"$HERE/kit.py" verify approved "$D" "$K" "$A"
list=$("$HERE/kit.py" names approved "$K" "$A"); mapfile -t names <<< "$list"
want=$(cd "$D" && sha256sum "${names[@]}" | awk '{print $2, "uploaded", "sha256:" $1}' | sort)
files() { "$GH" api --paginate "repos/$R/releases/$1/assets?per_page=100" --jq '.[] | "\(.name) \(.state) \(.digest)"' | sort; }
id=$("$GH" api --paginate "repos/$R/releases?per_page=100" --jq '.[] | select(.draft | not) | "\(.id) \(.tag_name)"' | awk -v t="$T" '$2 == t {print $1}')
if [ -n "$id" ]; then
  have=$(files "$id")
  [ "$have" = "$want" ] || die "$T is public already, with other content. Nothing was changed: find out why"
  echo "publish: $T is public already, and it is this kit"; exit 0
fi
"$GH" api "repos/$R/git/ref/tags/$T" --jq .ref   # GitHub would make a tag that is missing
id=$("$GH" api -X POST "repos/$R/releases" -f tag_name="$T" -f name="kernel $K $A" -F body=@"$HERE/release-notes.md" -F draft=true --jq .id)
[[ "$id" =~ ^[0-9]+$ ]] || die "GitHub gave no number for the draft: '$id'"
for f in "${names[@]}"; do
  "$GH" api -X POST "https://uploads.github.com/repos/$R/releases/$id/assets?name=$f" -H "Content-Type: application/octet-stream" --input "$D/$f" --jq .name \
    || echo "publish: no good answer for $f"
done
have=$(files "$id")
[ "$have" = "$want" ] || die "draft $id does not hold our files, so it stays a draft. Run this again"
"$GH" api -X PATCH "repos/$R/releases/$id" -F draft=false --jq .html_url || echo "publish: no good answer to making it public"
draft=$("$GH" api "repos/$R/releases/$id" --jq .draft)
[ "$draft" = false ] || die "release $id is still a draft. Run this again"
echo "publish: $T is out"
