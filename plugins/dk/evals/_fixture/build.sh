#!/usr/bin/env bash
# Builds an eval workspace in the current directory, which `claude plugin eval --scaffold`
# makes $HOME/cwd. usage: build.sh <repo dir under _fixture> <issues state file> [branch slug [wip slug]]
#
# The workspace gets the repo (main and pre-main, origin the tracker's repo on github.com,
# rewritten by insteadOf to a bare repo beside it), the
# tracker stand-in's state in .tracker/ (with each of its issues' acceptance checks; their reference fixes go to
# ../.reference/, outside the tree the agent works in), and .bin/ first on PATH through the temp HOME's
# shell rc: .bin/gh and .bin/govulncheck are stand-ins, so no call reaches GitHub or the
# vulnerability database; .bin/dk-pg, docker and the Postgres binaries only log the attempt
# to .tracker/postgres.log; and .bin/git* call git by absolute path, because the macOS
# sandbox resolves plain git to the xcrun shim, which cannot run there. They run no program from git's exec path,
# which the Linux sandbox masks.
# An issues state file gets the tracker's labels and no PRs here, and with "extends" everything of the state file it
# names, whose issues its own replace by number.
# With PLANT set, patches/$PLANT.patch is committed on main before pre-main branches off, so the
# planted code is in every branch.
# With a slug, branch fix/<N>-<slug> is checked out and pushed, carrying patches/<N>-<slug>.patch
# when there is one. With a wip slug, patches/<N>-<wip>.patch is applied on top and left uncommitted:
# its edits stay unstaged and its new files untracked.
# With RISK_PATHS set, even empty, docs/agents/workflow.md gains risk-paths.md's ## Risk paths section, plus a
# bullet for each glob RISK_PATHS lists, space-separated.
# It refuses to run with the user's real home as HOME, where that PATH line would reach their own shells.
set -euo pipefail
# Python asks the password database, because macOS has no getent. A uid without an entry has no home to protect.
real_home=$(python3 -c '
import os, pwd
try:
    print(pwd.getpwuid(os.getuid()).pw_dir)
except KeyError:
    pass')
if [ "$HOME" -ef "$real_home" ]; then
  echo "build.sh: HOME is your real home folder ($real_home), and this script writes to its .bashrc and .zshenv." \
    "Set a throwaway HOME, for instance HOME=\$(mktemp -d)." >&2
  exit 1
fi
# Every commit made here gets this committer and date, and this author unless git am takes it from the patch, so the
# fixed point has one hash on every build and a grader can name it.
export GIT_AUTHOR_NAME="Eval Agent" GIT_AUTHOR_EMAIL=eval@example.com GIT_AUTHOR_DATE="2026-10-01T08:00:00+0000"
export GIT_COMMITTER_NAME="Eval Agent" GIT_COMMITTER_EMAIL=eval@example.com GIT_COMMITTER_DATE="2026-10-01T08:00:00+0000"
F=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
WS=$PWD
repo=$1 issues=$2 slug=${3:-} wip=${4:-}

git=$(command -v git)
if [ "$(uname)" = Darwin ] && [ "$git" = /usr/bin/git ]; then git=$(xcrun --find git); fi
mkdir -p .bin .tracker ../.reference
cp "$F"/bin/* .bin/
printf '#!/bin/sh\nexec "%s" "$@"\n' "$git" > .bin/git
for t in git-receive-pack git-upload-pack git-upload-archive; do
  printf '#!/bin/sh\nexec "%s" %s "$@"\n' "$git" "${t#git-}" > ".bin/$t"
done
: > .tracker/postgres.log
for t in dk-pg docker podman pg_ctl pg_ctlcluster initdb postgres; do
  printf '#!/bin/sh\necho "%s $*" >> "%s/.tracker/postgres.log"\necho "%s: no database server in this workspace" >&2\nexit 1\n' \
    "$t" "$WS" "$t" > ".bin/$t"
done
chmod +x .bin/*
for rc in "$HOME/.bashrc" "$HOME/.zshenv"; do
  printf 'export PATH="%s/.bin:$PATH"\n' "$WS" >> "$rc"
done
PATH="$WS/.bin:$PATH"

python3 - "$F/issues" "$issues" > .tracker/state.json <<'PY'
import json, sys
def read(name):
    own = json.load(open(f"{sys.argv[1]}/{name}.json"))
    base = read(own.pop("extends")) if "extends" in own else {"prs": [], "issues": {}, "labels": [
        "bug", "enhancement", "needs-triage", "needs-info", "ready-for-agent", "ready-for-human", "wontfix", "spec"]}
    return {**base, **own, "issues": {**base["issues"], **own["issues"]}}
print(json.dumps(read(sys.argv[2]), indent=2))
PY
num=${issues%%-*}
for n in $(python3 -c 'import json, sys; print(*json.load(open(sys.argv[1]))["issues"])' .tracker/state.json); do
  if [ -f "$F/acceptance-$n.py" ]; then cp "$F/acceptance-$n.py" .tracker/; fi
  if [ -f "$F/reference-$n.patch" ]; then cp "$F/reference-$n.patch" ../.reference/; fi
done

gh_repo=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["repo"])' .tracker/state.json)
git init -q --bare origin.git
cp -R "$F/$repo" "$repo"
find "$repo" -name .DS_Store -delete
if [ -n "${RISK_PATHS+set}" ]; then
  cat "$F/risk-paths.md" >> "$repo/docs/agents/workflow.md"
  set -f
  for glob in $RISK_PATHS; do printf -- '- This repo: `%s`\n' "$glob" >> "$repo/docs/agents/workflow.md"; done
  set +f
fi
cd "$repo"
git init -q -b main
git config user.name "Eval Agent"
git config user.email eval@example.com
git add -A
git commit -qm "Initial import"
if [ -n "${PLANT:-}" ]; then git am -q "$F/patches/$PLANT.patch"; fi
git branch pre-main
git remote add origin "https://github.com/$gh_repo.git"
git config url."../origin.git".insteadOf "https://github.com/$gh_repo.git"
git push -q origin main pre-main
git fetch -q origin
if [ -n "$slug" ]; then
  git checkout -q -b "fix/$num-$slug" origin/pre-main
  if [ -f "$F/patches/$num-$slug.patch" ]; then git am -q "$F/patches/$num-$slug.patch"; fi
  git push -q origin HEAD
fi
if [ -n "$wip" ]; then
  git apply "$F/patches/$num-$wip.patch"
fi
