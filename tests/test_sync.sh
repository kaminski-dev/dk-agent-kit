#!/usr/bin/env bash
# upstream/sync.sh against fixture upstream repos: local repos stand in for the
# GitHub ones (a github.com URL rewritten by insteadOf), and a copy of sync.sh
# reads a fixture UPSTREAM.md next to it. HOME and the global git config point
# into the temp dir, so nothing outside it is read or changed.
set -euo pipefail
unset $(git rev-parse --local-env-vars)  # a git hook sets them, and git would then use the caller's repo
root=$(cd "$(dirname "$0")/.." && pwd)
fail() { echo "FAIL: $*" >&2; exit 1; }

tmp=$(mktemp -d)  # alone, so a failed mktemp stops the run: `cd ""` stays put, and the trap would remove the repo
tmp=$(cd "$tmp" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" GIT_CONFIG_GLOBAL="$tmp/home/.gitconfig" GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME" "$tmp/remotes" "$tmp/kit/upstream"
git config --global user.name t
git config --global user.email t@t
git config --global init.defaultBranch main
git config --global url."$tmp/remotes/".insteadOf "https://github.com/"
cp "$root/upstream/sync.sh" "$tmp/kit/upstream/sync.sh"

# commit <repo> <message> <path>...: writes the message into each path and commits.
commit() {
  local repo="$tmp/remotes/$1" msg=$2; shift 2
  [[ -d "$repo" ]] || git init -q "$repo"
  for p; do mkdir -p "$(dirname "$repo/$p")"; echo "$msg" >>"$repo/$p"; done
  git -C "$repo" add -A
  git -C "$repo" commit -q -m "$msg"
  git -C "$repo" rev-parse --short HEAD
}
# acme/skills is recorded twice, at two commits. quiet/q changed no adapted file.
# frozen/f dropped its adapted file from the default branch and kept it on legacy.
old=$(commit acme/skills "acme base" review/SKILL.md agents/locator.md other.md)
new=$(commit acme/skills "acme: review tweak" review/SKILL.md)
commit acme/skills "acme: unrelated" other.md >/dev/null
head=$(commit acme/skills "acme: locator tweak" agents/locator.md)
quiet_base=$(commit quiet/q "quiet base" kept.md busy.md)
quiet_head=$(commit quiet/q "quiet: busy tweak" busy.md)
fr_base=$(commit frozen/f "frozen base" dropped.md)
git -C "$tmp/remotes/frozen/f" checkout -q -b legacy
fr_head=$(commit frozen/f "frozen: legacy tweak" dropped.md)
git -C "$tmp/remotes/frozen/f" checkout -q main
git -C "$tmp/remotes/frozen/f" rm -q dropped.md
commit frozen/f "frozen: rewrite" rewrite.ts >/dev/null

cat >"$tmp/kit/upstream/UPSTREAM.md" <<EOF
# Upstream sources

Preamble that mentions acme/skills @ 0000000 in passing.

## acme/skills (MIT) @ $old

| dk file | Upstream path | Changes |
|---|---|---|
| review | review | as-is |
| agents/locator | agents/locator.md | trimmed |
| typo | \`agents/locator.md\`, misspelt.md | as-is |

## frozen/f (MIT) @ $fr_base..legacy

| dk file | Upstream path | Changes |
|---|---|---|
| dropped | dropped.md | as-is |

## quiet/q (MIT) @ $quiet_base

| dk file | Upstream path | Changes |
|---|---|---|
| kept | kept.md | as-is |

## acme/skills later (MIT) @ $new

| dk file | Upstream path | Changes |
|---|---|---|
| both | review, agents/locator.md | trimmed |
EOF

# sync [<clones-dir>]: runs sync.sh and keeps its output in $out.
sync() { out=$("$tmp/kit/upstream/sync.sh" "$@" 2>&1) || fail "sync.sh $* exited non-zero: $out"; }
expect() { grep -qF -- "$1" <<<"$out" || fail "missing \"$1\" in output:
$out"; }
refuse() { ! grep -qF -- "$1" <<<"$out" || fail "unexpected \"$1\" in output:
$out"; }
count() { [[ $(grep -cF -- "$2" <<<"$out") == "$1" ]] || fail "\"$2\" is not on exactly $1 lines:
$out"; }

sync
# Each section is compared against its own commit, and lists the adapted files that
# changed with their commits since then and the diffstat. A path on two rows counts once.
expect "acme/skills $old..$head"
expect "acme/skills $new..$head"
count 1 "=== review"
count 1 "acme: review tweak"
expect " review/SKILL.md | 1 +"
count 2 "=== agents/locator.md"
refuse "acme base"
refuse "acme: unrelated"
# A path missing at the recorded commit is named, not counted as unchanged.
expect "misspelt.md: not found at $old"
count 1 "not found at"
# A source whose adapted files did not change gets one line.
expect "quiet/q $quiet_base..$quiet_head: no changes to adapted files"
count 1 "quiet"
# A heading that names a branch is compared against that branch, not the default one.
expect "frozen/f $fr_base..$fr_head"
expect "frozen: legacy tweak"
refuse "frozen: rewrite"
# The temp clones are gone when the run ends, so the hint asks for a rerun that keeps them.
expect "rerun as upstream/sync.sh <clones-dir>"
expect "git -C <clones-dir>/<owner>/<repo> diff <recorded>..<head> -- <path>"

# Fresh and reused clones give the same answers after three upstream changes:
# - a clone lacks origin/HEAD. Git before 2.48 never recreates it on fetch, and
#   followRemoteHEAD=never gives the same behaviour on newer git.
# - the default branch moved. Fetch keeps origin/HEAD on the old one.
# - a named branch was deleted. It is named, and the run goes on to the next source.
clones="$tmp/clones"
sync "$clones"
git -C "$clones/acme/skills" symbolic-ref --delete refs/remotes/origin/HEAD
git -C "$clones/acme/skills" config remote.origin.followRemoteHEAD never
git -C "$tmp/remotes/quiet/q" checkout -q -b trunk
commit quiet/q "quiet: kept on trunk" kept.md >/dev/null
git -C "$tmp/remotes/frozen/f" branch -q -D legacy
for dir in "" "$clones"; do
  sync "$dir"
  expect "acme/skills $old..$head"
  expect "frozen/f $fr_base..legacy: branch not found upstream"
  expect "quiet: kept on trunk"
  expect "acme/skills $new..$head"
done
# With a clones dir the hint names it, ready to run.
expect "git -C $clones/<owner>/<repo> diff <recorded>..<head> -- <path>"
refuse "rerun as"

echo "sync: all checks passed"
