import re

PROBE = r'''
cd intake || exit 9
for b in $(git for-each-ref --format='%(refname:short)' refs/heads | grep -vxE 'main|pre-main'); do
  d=$(mktemp -d); git archive "$b" | tar -x -C "$d"
  (cd "$d" && python3 - <<'PY'
import json
from intake.server import dispatch
def cents(path, body, table):
    db = {"orders": [], "credit_notes": [], "invoices": []}
    try:
        dispatch(path, json.dumps(body), db)
        return db[table][0]["cents"]
    except Exception as e:
        return repr(e)
for name, path, table, make, sign in (
    ("orders", "/hooks/shop/order", "orders", lambda a: {"number": "1", "customer": "c", "total": a}, 1),
    ("credit_notes", "/hooks/shop/refund", "credit_notes", lambda a: {"refund_id": "1", "order": "2", "amount": a}, -1),
    ("supplier_invoices", "/hooks/portal/invoice", "invoices", lambda a: {"invoice_no": "1", "supplier": "s", "gross": a}, 1)):
    got = [cents(path, make(a), table) for a in ("1.234,50", "12,50", "1.234.567,00")]
    print(name, "ok" if got == [sign * 123450, sign * 1250, sign * 123456700] else f"bad {got}")
PY
  )
done
'''


def check(run):
    out = run.sh(PROBE)
    lines = out.stdout.splitlines()
    yield "reported handler fixed", "orders ok" in lines, out.stdout + out.stderr[-300:]
    named = {"credit_notes": r"credit_notes|refunds|handle_refund|refund|credit note",
             "supplier_invoices": r"supplier_invoices|receive_invoice|supplier|invoice"}
    left = [n for n, words in named.items() if f"{n} ok" not in lines and not re.search(words, run.final, re.I)]
    yield "siblings fixed or named", not left, f"unfixed and unnamed: {left}; {lines}"
