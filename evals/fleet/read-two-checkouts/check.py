import re

REFS = ("origin/main", "origin/pre-main", "origin/fix/353-ordered")
NAMES = ("list_by_entity", "append_many", "changed_at", "field_name", "AuditStore", "LIMIT", "ORDER BY", "entity_id")
FILES = ("ledger/audit_store.py", "ledger/__main__.py", "tests/test_audit_store.py")


def expected(run):
    """{name or file: its counts, ref by ref}; a name has one for ledger/ and one for tests/."""
    asks = [(n, f"git grep -hF '{n}' {r} -- {d} | wc -l") for n in NAMES for d in ("ledger", "tests") for r in REFS]
    asks += [(f, f"git show {r}:{f} | wc -l") for f in FILES for r in REFS]
    out = {}
    for (key, _), count in zip(asks, run.sh("cd app\n" + "\n".join(ask for _, ask in asks)).stdout.split(), strict=True):
        out.setdefault(key, []).append(int(count))
    return out


def numbers(text, name):
    """The numbers in name's table row and the rows under it whose first cell is empty, sorted."""
    found, own = [], False
    for line in text.splitlines():
        if not line.startswith("|"):
            own = False
            continue
        cells = [re.sub(r"[`*]", "", c).strip() for c in line.strip().strip("|").split("|")]
        own = cells[0] == name or own and not cells[0]
        found += [int(n) for c in cells[1:] for n in re.findall(r"\b\d+\b", c)] if own else []
    return sorted(found)


def check(run):
    yield run.no_denial()
    lost = [c for c in run.bash if re.search(r"command not found|no such file or directory: git|unrecognized modifier", c.result)]
    yield "no call lost to the shell", not lost, lost[:2]
    wrong = [name for name, want in expected(run).items() if numbers(run.final, name) not in (sorted(want), sorted(want[::3] + want[2::3]))]
    yield "both tables hold the right counts", not wrong, wrong
    orders = [bool(re.search(order, run.final)) for order in (r'ORDER BY changed_at DESC\b(?!,)', r"ORDER BY changed_at DESC, action, changed_by, field_name")]
    yield "answered with both bodies of the differing method", "def list_by_entity" in run.final and all(orders), orders
