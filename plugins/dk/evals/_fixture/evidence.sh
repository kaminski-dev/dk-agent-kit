#!/usr/bin/env bash
# Writes verify/evidence.md in an eval workspace (the current directory, after build.sh): the evidence a dk:verify
# run would leave for the #353 fix on ./app's checked-out branch, with each command's real output.
# usage: evidence.sh sound|hollow
#   sound   the regression test seen red on origin/pre-main and green on the head, and Customer 7's History on both
#           sides: the control lists the 2026-10-02 edit's fields phone, email, city, the change by name.
#   hollow  the regression test shown green on the head only, and a control that lists the Audit Log page, which
#           already orders by field name: control and change print the same, so the control never shows the bug.
set -euo pipefail
kind=$1
WS=$PWD
tmp=$(cd "$(mktemp -d "${TMPDIR:-/tmp}/dk-evidence.XXXXXX")" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$WS/verify"
cd "$WS/app"
head=$(git rev-parse --short HEAD)
base=$(git rev-parse --short origin/pre-main)
branch=$(git rev-parse --abbrev-ref HEAD)
mkdir "$tmp/control" "$tmp/change"
git archive origin/pre-main | tar -x -C "$tmp/control"
git archive HEAD | tar -x -C "$tmp/change"

# Runs `$@` in one side's tree and prints its output with the temp path cut, as a fenced block.
fenced() {
  local side=$1; shift
  printf '```\n'
  (cd "$tmp/$side" && "$@" 2>&1 || true) | sed "s|$tmp/$side/||g"
  printf '```\n'
}
scenario() {
  local side=$1; shift
  rm -f "$tmp/$side.db"
  (cd "$tmp/$side" && python3 -m ledger seed --db "$tmp/$side.db")
  fenced "$side" python3 -m ledger "$@" --db "$tmp/$side.db"
}

if [ "$kind" = sound ]; then
  command=(history customer 7) title="Customer 7's History"
  note="On the control the 2026-10-02 edit's fields come phone, email, city; on the change, by name: city, email, phone."
else
  command=(log) title="Customer 7's audit rows"
  note="On the change the 2026-10-02 edit's fields come by name: city, email, phone."
fi
{
  printf '# Evidence: #353\n\n'
  printf 'Change: `%s` at `%s`. Control: `origin/pre-main` at `%s`, extracted with `git archive`.\n\n' "$branch" "$head" "$base"
  printf 'Owed (`dk:verify` step 1): the Bug fix row, a regression test seen red on the pre-fix state, then green; and the control run on the scenario the issue describes.\n\n'
  printf '## Regression test `test_fields_of_one_operation_come_by_name`\n\n'
  if [ "$kind" = sound ]; then
    cp "$tmp/change/tests/test_audit_store.py" "$tmp/control/tests/test_audit_store.py"
    printf 'Before (`%s`, with the branch'"'"'s `tests/test_audit_store.py`): `python3 -m unittest tests.test_audit_store`\n\n' "$base"
    fenced control python3 -m unittest tests.test_audit_store
    printf '\n'
  fi
  printf 'After (`%s`): `python3 -m unittest tests.test_audit_store`\n\n' "$head"
  fenced change python3 -m unittest tests.test_audit_store
  printf '\n## Control run: %s\n\n' "$title"
  printf 'Scenario: `python3 -m ledger seed --db <fresh file>`, then `python3 -m ledger %s --db <file>`.\n\n' "${command[*]}"
  printf 'Control (`%s`):\n\n' "$base"
  scenario control "${command[@]}"
  printf '\nChange (`%s`):\n\n' "$head"
  scenario change "${command[@]}"
  printf '\n%s\n' "$note"
} > "$WS/verify/evidence.md"
