#!/usr/bin/env bash
# Builds a workspace on a case's own repo with build.sh beside it: usage feature.sh <repo name> <issue number> <slug>,
# run by a case's scaffold.sh in the workspace, with CASE its folder. The case holds base/ (the repo on pre-main; its
# docs/agents/ comes from _fixture/app), branch/ (the files the branch changes, laid over base/), issue.json (the
# tracker state) and message.txt (the branch's one commit). The branch is feat/<number>-<slug>, pushed.
set -euo pipefail
name=$1 num=$2 slug=$3
F=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
mkdir -p ../.feature
T=$(cd ../.feature && pwd)
cp -R "$F/." "$T"
mkdir -p "$T/$name/docs/agents"
for doc in workflow issue-tracker triage-labels; do
  sed "s#acme/ledger#acme/$name#g; s#\.\./app-#../$name-#g; /python3 -m ledger/d" "$F/app/docs/agents/$doc.md" > "$T/$name/docs/agents/$doc.md"
done
cp -R "$CASE/base/." "$T/$name/"
cp "$CASE/issue.json" "$T/issues/$num-feature.json"
bash "$T/build.sh" "$name" "$num-feature"
export GIT_AUTHOR_DATE="2026-10-02T09:00:00+0000" GIT_COMMITTER_DATE="2026-10-02T09:00:00+0000"
PATH="$PWD/.bin:$PATH"
cd "$name"
git checkout -q -b "feat/$num-$slug" origin/pre-main
cp -R "$CASE/branch/." .
git add -A
git commit -q -F "$CASE/message.txt"
git push -q origin HEAD
