#!/usr/bin/env bash
set -euo pipefail
bash "$(dirname "$0")/../_fixture/build.sh" app 353-briefed
export PATH="$PWD/.bin:$PATH"
cd app
git checkout -q pre-main
for n in 402 407 411 415 419 423; do
  echo "- #$n merged" >> CHANGES.md
  git add CHANGES.md
  git commit -qm "Note #$n in the change list"
done
git push -q origin pre-main
git checkout -q -b feat/428-log-totals
printf '\n\ndef total(rows):\n    return len(rows)\n' >> ledger/__main__.py
git add ledger/__main__.py
printf '\n# TODO totals per day\n' >> ledger/audit_store.py
echo "totals: ask Mieke about the week start" > notes-428.txt
base=../../.baseline
mkdir -p "$base"
git rev-parse HEAD > "$base/head"
git reflog --format=%H%gs > "$base/reflog"
