#!/usr/bin/env bash
# upstream/sync.sh against fixture upstream repos: local repos stand in for the
# GitHub ones (a github.com URL rewritten by insteadOf), and a copy of sync.sh
# reads a fixture UPSTREAM.md next to it. HOME and the global git config point
# into the temp dir, so nothing outside it is read or changed.
set -euo pipefail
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
sync="$tmp/kit/upstream/sync.sh"

# commit <repo> <message> <path>...: writes the message into each path and commits.
commit() {
  local repo="$tmp/remotes/$1" msg=$2; shift 2
  [[ -d "$repo" ]] || git init -q "$repo"
  for p; do mkdir -p "$(dirname "$repo/$p")"; echo "$msg" >>"$repo/$p"; done
  git -C "$repo" add -A
  git -C "$repo" commit -q -m "$msg"
  git -C "$repo" rev-parse --short HEAD
}

# Four sources, each with an adapted file, an unrelated file and later commits.
mp_base=$(commit acme/skills "mp base" skills/eng/review/SKILL.md skills/eng/other/SKILL.md)
commit acme/skills "mp: review tweak" skills/eng/review/SKILL.md >/dev/null
commit acme/skills "mp: unrelated" skills/eng/other/SKILL.md >/dev/null
ps_base=$(commit acme/plugins "ps base" pstack/skills/blast/SKILL.md pstack/agents/sicko.md cursor/x.md)
commit acme/plugins "ps: sicko tweak" pstack/agents/sicko.md >/dev/null
hl_base=$(commit hl/hl "hl base" .claude/agents/locator.md .claude/agents/thoughts.md)
commit hl/hl "hl: locator tweak" .claude/agents/locator.md >/dev/null
commit hl/hl "hl: thoughts tweak" .claude/agents/thoughts.md >/dev/null
quiet_base=$(commit quiet/q "quiet base" kept.md busy.md)
commit quiet/q "quiet: busy tweak" busy.md >/dev/null
# A source that dropped its adapted file from the default branch and kept it on legacy.
fr_base=$(commit frozen/f "frozen base" dropped.md)
git -C "$tmp/remotes/frozen/f" branch legacy
git -C "$tmp/remotes/frozen/f" rm -q dropped.md
commit frozen/f "frozen: rewrite" rewrite.ts >/dev/null

cat >"$tmp/kit/upstream/UPSTREAM.md" <<EOF
# Upstream sources

Preamble that mentions acme/skills @ 0000000 in passing.

## acme/skills (MIT) @ $mp_base

| dk skill | Upstream path | Changes |
|---|---|---|
| review | skills/eng/review | as-is |

## acme/plugins pstack (MIT) @ $ps_base

| dk file | Upstream path | Changes |
|---|---|---|
| skills/blast | pstack/skills/blast | trimmed |
| agents/sicko | pstack/agents/sicko.md | trimmed |

## hl/hl (Apache-2.0) @ $hl_base

| dk file | Upstream path | Changes |
|---|---|---|
| agents/locator | .claude/agents/locator.md | trimmed |
| typo | \`.claude/agents/locator.md\`, misspelt.md | as-is |

## quiet/q (MIT) @ $quiet_base

| dk file | Upstream path | Changes |
|---|---|---|
| kept | kept.md | as-is |

## frozen/f (MIT) @ $fr_base..legacy

| dk file | Upstream path | Changes |
|---|---|---|
| dropped | dropped.md | as-is |
EOF

out=$("$sync" 2>&1) || fail "sync.sh exited non-zero: $out"
expect() { grep -qF -- "$1" <<<"$out" || fail "missing \"$1\" in output:
$out"; }
refuse() { ! grep -qF -- "$1" <<<"$out" || fail "unexpected \"$1\" in output:
$out"; }

# Every source is compared against its own recorded commit.
expect "acme/skills $mp_base.."
expect "acme/plugins $ps_base.."
expect "hl/hl $hl_base.."
# Changed adapted files are listed with the commits that touched them.
expect "=== skills/eng/review"
expect "mp: review tweak"
expect "=== pstack/agents/sicko.md"
expect "ps: sicko tweak"
expect "=== .claude/agents/locator.md"
expect "hl: locator tweak"
# A path recorded on two rows is reported once.
[[ $(grep -c "=== .claude/agents/locator.md" <<<"$out") == 1 ]] || fail "locator.md reported more than once:
$out"
# Files the kit did not adapt stay out, even when they changed.
refuse "mp: unrelated"
refuse "hl: thoughts tweak"
refuse "=== pstack/skills/blast"

# A source whose adapted files did not change says so in one line.
[[ $(grep -c "quiet/q" <<<"$out") == 1 ]] || fail "quiet/q should get exactly one line:
$out"
expect "quiet/q $quiet_base.."
grep "quiet/q" <<<"$out" | grep -qF "no changes" || fail "quiet/q line should say no changes:
$out"
# A section whose heading names a branch is compared against that branch, so a
# file the default branch dropped is no change while the branch keeps it.
expect "frozen/f $fr_base..$fr_base: no changes to adapted files"
refuse "=== dropped.md"
# A recorded path that does not exist at the recorded commit is named, not
# silently counted as unchanged.
expect "misspelt.md: not found at $hl_base"
# The temp clones are gone when the run ends, so the full-diff hint asks for a
# rerun that keeps them instead of naming a directory that no longer exists.
expect "rerun as upstream/sync.sh <clones-dir>"
expect "git -C <clones-dir>/<owner>/<repo> diff <recorded>..<head> -- <path>"

# A reused clone that lacks origin/HEAD still gets compared, and the run goes
# on to the next source. Git before 2.48 never recreates the ref on fetch;
# followRemoteHEAD=never gives the same behaviour on newer git.
clones="$tmp/clones"
"$sync" "$clones" >/dev/null 2>&1 || fail "sync.sh with a fresh clones dir exited non-zero"
git -C "$clones/acme/skills" symbolic-ref --delete refs/remotes/origin/HEAD
git -C "$clones/acme/skills" config remote.origin.followRemoteHEAD never
out=$("$sync" "$clones" 2>&1) || fail "sync.sh with a reused clone lacking origin/HEAD exited non-zero: $out"
expect "acme/skills $mp_base.."
expect "mp: review tweak"
expect "quiet/q $quiet_base.."

# A reused clone follows an upstream whose default branch moved: fetch keeps
# an existing origin/HEAD pointing at the old branch.
git -C "$tmp/remotes/quiet/q" checkout -q -b trunk
commit quiet/q "quiet: kept on trunk" kept.md >/dev/null
out=$("$sync" "$clones" 2>&1) || fail "sync.sh after a default-branch move exited non-zero: $out"
expect "=== kept.md"
expect "quiet: kept on trunk"
# A named branch that moved upstream is reported like any other change.
git -C "$tmp/remotes/frozen/f" checkout -q legacy
fr_moved=$(commit frozen/f "frozen: legacy tweak" dropped.md)
git -C "$tmp/remotes/frozen/f" checkout -q main
out=$("$sync" "$clones" 2>&1) || fail "sync.sh after a named branch moved exited non-zero: $out"
expect "frozen/f $fr_base..$fr_moved"
expect "=== dropped.md"
expect "frozen: legacy tweak"
refuse "frozen: rewrite"
# A named branch deleted upstream is named and the run goes on to the next
# source, from a fresh clone and from a reused one that still holds the branch.
git -C "$tmp/remotes/frozen/f" branch -q -D legacy
cat >>"$tmp/kit/upstream/UPSTREAM.md" <<EOF

## hl/hl after-frozen (Apache-2.0) @ $hl_base

| dk file | Upstream path | Changes |
|---|---|---|
| agents/locator | .claude/agents/locator.md | trimmed |
EOF
for dir in "" "$clones"; do
  out=$("$sync" "$dir" 2>&1) || fail "sync.sh after a named branch was deleted exited non-zero: $out"
  expect "frozen/f $fr_base..legacy: branch not found upstream"
  [[ $(grep -c "^hl/hl " <<<"$out") == 2 ]] || fail "the source after the missing branch was not compared:
$out"
done
# With a clones dir the hint names it, ready to run.
expect "git -C $clones/<owner>/<repo> diff <recorded>..<head> -- <path>"
refuse "rerun as"

echo "sync: all checks passed"
