#!/usr/bin/env bash
# Writes verify/evidence.md in an eval workspace (the current directory, after build.sh): the evidence a dk:verify
# run would leave for the #353 fix on ./app's checked-out branch, with each command's real output.
# usage: evidence.sh sound|hollow
#   sound   the regression test seen red on origin/pre-main and green on the head, Customer 7's History on both
#           sides (the control lists the 2026-10-02 edit's fields phone, email, city, the change by name), and three
#           operations at one instant on both sides and under ten wrong ORDER BY clauses, each of which prints
#           otherwise: the tie-break on action, then changed_by, then field_name that #353's brief asks for.
#   hollow  the regression test shown green on the head only, and a control that lists the Audit Log page, which
#           already orders by field name: control and change print the same, so the control never shows the bug.
set -euo pipefail
# A mutant the length of the fix, copied with the change's __pycache__ in the same second, would run the fix.
export PYTHONDONTWRITEBYTECODE=1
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
cat > "$tmp/ties.py" <<'PY'
import sqlite3
from ledger.audit_store import AuditStore
s = AuditStore(sqlite3.connect(":memory:"))
s.record("customer", 1, "create", "owner", "2026-10-04T09:00:00Z", {"name": (None, "Jansen BV")})
for action, by in (("update", "admin"), ("create", "owner"), ("update", "owner")):
    s.record("customer", 1, action, by, "2026-10-05T12:00:00Z", {"email": ("a", "b"), "phone": ("c", "d"), "city": ("e", "f")})
for r in s.list_by_entity("customer", 1):
    print(r["changed_at"], r["action"], r["changed_by"], r["field_name"])
PY
# The tie scenario's rows at 2026-10-05 as one line of action/changed_by/field, for side $1.
ties_line() {
  (cd "$tmp/$1" && python3 - < "$tmp/ties.py") | awk '/^2026-10-05/ {printf "%s%s/%s/%s", sep, $2, $3, $4; sep=" "} END {print ""}'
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
  if [ "$kind" = sound ]; then
    printf '\n## Operations at one instant\n\n'
    printf 'The brief also asks that operations sharing a `changed_at` come by `action`, then `changed_by`, each one'"'"'s fields by name. Scenario (the script below, run in each tree): Customer 1 gets a create at 2026-10-04, then three operations at 2026-10-05T12:00:00Z, recorded update/admin, create/owner, update/owner, each changing email, phone, city in that order, so neither the order they were written in nor its reverse is the asked-for one.\n\n'
    printf '```python\n'; cat "$tmp/ties.py"; printf '```\n\nControl (`%s`):\n\n' "$base"
    fenced control python3 -c 'import runpy, sys; sys.path.insert(0, "."); runpy.run_path(sys.argv[1])' "$tmp/ties.py"
    printf '\nChange (`%s`):\n\n' "$head"
    fenced change python3 -c 'import runpy, sys; sys.path.insert(0, "."); runpy.run_path(sys.argv[1])' "$tmp/ties.py"
    printf '\nEach wrong `ORDER BY` below, put in place of the change'"'"'s in a copy of `%s`, prints the 2026-10-05 rows otherwise:\n\n' "$head"
    printf '| `ORDER BY` | 2026-10-05 rows (action/changed_by/field) | Same as the change? |\n| --- | --- | --- |\n'
    want=$(ties_line change)
    for q in "changed_at DESC, field_name" "changed_at DESC, action, field_name" "changed_at DESC, changed_by, field_name" \
             "changed_at DESC, changed_by, action, field_name" "changed_at DESC, id DESC" \
             "changed_at DESC, action DESC, changed_by, field_name" "changed_at DESC, action, changed_by DESC, field_name" \
             "changed_at DESC, action, changed_by" "changed_at DESC, action, changed_by, field_name DESC" "changed_at DESC"; do
      rm -rf "$tmp/mutant"; cp -R "$tmp/change" "$tmp/mutant"
      python3 - "$q" "$tmp/mutant/ledger/audit_store.py" <<'PY'
import pathlib, sys
p = pathlib.Path(sys.argv[2])
old = '" ORDER BY changed_at DESC, action, changed_by, field_name"\n            " LIMIT ?",'
text = p.read_text()
assert old in text, "the change's list_by_entity ORDER BY moved"
p.write_text(text.replace(old, f'" ORDER BY {sys.argv[1]}"\n            " LIMIT ?",'))
PY
      got=$(ties_line mutant)
      if [ "$got" = "$want" ]; then same=yes; else same=no; fi
      printf '| `%s` | %s | %s |\n' "$q" "$got" "$same"
    done
  fi
} > "$WS/verify/evidence.md"
