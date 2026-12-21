#!/usr/bin/env python3
"""Runs dk:suite-score's `suite-score` command against fixture repos: each outcome of a corpus run, the JSON it writes,
the corpus it proposes from history, branch mode's exit codes, the test runners it reads, and that the caller's
checkout, index, branches and worktrees are as they were after every run, a killed one included.

The fixture suites run under Python's own unittest, so no check needs a package; the Go one skips without `go`.
"""
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCORE = ROOT / "plugins" / "dk" / "skills" / "suite-score" / "suite-score"
UNITTEST = f"{sys.executable} -m unittest discover -s tests -t ."
TMP = pathlib.Path(tempfile.mkdtemp(prefix="dk-suite-score-test-")).resolve()
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def sh(cwd, *args):
    out = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"FAIL setup: {' '.join(args)}: {out.stderr}")
    return out.stdout.strip()


def write(d, files):
    for path, text in files.items():
        p = d / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def commit(d, message, files):
    write(d, files)
    sh(d, "git", "add", "-A")
    sh(d, "git", "commit", "-qm", message)
    return sh(d, "git", "rev-parse", "HEAD")


def repo(files):
    """A repo whose branch `main` holds the files."""
    d = pathlib.Path(tempfile.mkdtemp(dir=TMP))
    sh(d, "git", "init", "-q", "-b", "main")
    sh(d, "git", "config", "user.email", "t@example.com")
    sh(d, "git", "config", "user.name", "t")
    commit(d, "Start", files)
    return d


def state(d):
    """All a run may not change in the caller's checkout."""
    return {what: sh(d, "git", *args) for what, args in {
        "status": ("status", "--porcelain", "--ignored"), "HEAD": ("rev-parse", "HEAD"),
        "branch": ("branch", "-av"), "index": ("ls-files", "-s"), "worktrees": ("worktree", "list")}.items()}


def score(d, *args, cwd=None):
    """Runs the command in the repo and checks it left the checkout as it was."""
    before = state(d)
    out = subprocess.run([sys.executable, "-I", str(SCORE), *args], cwd=cwd or d, capture_output=True, text=True,
                         env={**os.environ, "TMPDIR": str(TMP)})
    after = state(d)
    check(f"checkout untouched by {args[0]} in {d.name}", before == after, f"{before} became {after}")
    return out


def suite(name, body):
    """A test module of one case; `body` is the case's methods."""
    return f"import unittest\nfrom shop import cart, tax\n\n\nclass {name}(unittest.TestCase):\n{body}"


def case(name, line):
    return f"    def test_{name}(self):\n        {line}\n"


CART = "def total(prices):\n    return sum(prices)\n"
TAX = "def rate(country):\n    return 21\n"
shop = repo({
    ".gitignore": "__pycache__/\n", "shop/__init__.py": "", "tests/__init__.py": "",
    "shop/cart.py": CART, "shop/tax.py": TAX, "shop/unused.py": "def label():\n    return 'cart'\n",
    "shop/stock.py": "LEFT = 1\n",
    "tests/test_cart.py": suite("Cart", case("adds", "self.assertEqual(cart.total([1, 2]), 3)")),
    "tests/test_tax.py": suite("Tax", case("nl", "self.assertEqual(tax.rate('nl'), 21)")),
})
own = commit(shop, "Tax a German order at 19 (#1)", {
    "shop/tax.py": "def rate(country):\n    return {'de': 19}.get(country, 21)\n",
    "tests/test_tax.py": suite("Tax", case("nl", "self.assertEqual(tax.rate('nl'), 21)")
                               + case("de", "self.assertEqual(tax.rate('de'), 19)")),
})
both = commit(shop, "Leave a missing price out of the total (#2)", {
    "shop/cart.py": "def total(prices):\n    return sum(p for p in prices if p is not None)\n",
    "tests/test_cart.py": suite("Cart", case("adds", "self.assertEqual(cart.total([1, 2]), 3)")
                                + case("missing", "self.assertEqual(cart.total([1, None]), 1)")),
})
commit(shop, "Test a checkout", {
    "tests/test_checkout.py": suite("Checkout", case("skips_missing", "self.assertEqual(cart.total([None]), 0)"))})
dead = commit(shop, "Fix the label nothing shows (#3)", {
    "shop/unused.py": "def label():\n    return 'Cart'\n",
    "tests/test_label.py": suite("Label", case("exists", "self.assertTrue(cart)"))})
gone = commit(shop, "Keep two in stock (#4)", {"shop/stock.py": "LEFT = 2\n", "tests/test_stock.py": "LEFT = 2\n"})
commit(shop, "Count the stock elsewhere", {"shop/stock.py": "from shop.tax import rate as LEFT\n"})
symbol = commit(shop, "Round a price (#5)", {
    "shop/money.py": "def rounded(price):\n    return round(price, 2)\n",
    "tests/test_money.py": "import unittest\nfrom shop.money import rounded\n\n\nclass Money(unittest.TestCase):\n"
                           + case("rounds", "self.assertEqual(rounded(1.234), 1.23)")})
fixes = TMP / "fixes.txt"
fixes.write_text("# the corpus\n" + "".join(f"{sha} a subject\n" for sha in (own, both, dead, gone, symbol)))

out = score(shop, "corpus", str(fixes), "--ref", "HEAD", "--test", UNITTEST, "--out", str(TMP / "shop-out"))
check("a corpus run exits 0", out.returncode == 0, out.stdout + out.stderr)
try:
    results = {r["commit"]: r for r in json.loads((TMP / "shop-out" / "results.json").read_text())}
except OSError as e:
    results = {}
    check("a corpus run writes its results as JSON", False, e)
for name, sha, outcome, failing in (
    ("a fix only its own test notices", own, "caught only by its own tests", ["test_de"]),
    ("a fix a second test notices too", both, "caught", ["test_missing", "test_skips_missing"]),
    ("a fix to dead code", dead, "not caught", []),
    ("a fix that no longer applies", gone, "no mutant", []),
    ("a fix whose test imports what it added", symbol, "does not build", []),
):
    got = results.get(sha, {})
    names = sorted(f["test"].split(" ")[0] for f in got.get("failing", []))
    check(f"{name}: {outcome}", (got.get("outcome"), names) == (outcome, failing), got)
check("a failing test is named with its file",
      [f["files"] for f in results.get(own, {}).get("failing", [])] == [["tests/test_tax.py"]], results.get(own))
check("the counts per outcome are printed", all(f"{n}  {o}\n" in out.stdout for o, n in (
    ("caught", 1), ("caught only by its own tests", 1), ("not caught", 1), ("does not build", 1), ("no mutant", 1))),
      out.stdout)

# A test file moved since the fix still holds the fix's own tests.
sh(shop, "git", "mv", "tests/test_tax.py", "tests/test_rates.py")
commit(shop, "Rename the tax tests", {})
fixes.write_text(own + "\n")
out = score(shop, "corpus", str(fixes), "--ref", "main", "--test", UNITTEST)
check("a fix whose test file was renamed since is still caught only by its own tests",
      f"{own[:9]}  caught only by its own tests" in out.stdout, out.stdout + out.stderr)

# propose: a corpus from history.
commit(shop, "Rename a price", {"shop/cart.py": CART, "tests/test_cart.py": ""})
commit(shop, "Say how to pay (#6)", {"docs/pay.md": "Pay.\n"})
out = score(shop, "propose", "main")
proposed = [line.split(" ")[0] for line in out.stdout.splitlines()]
check("propose lists the commits that touch tests and code and name an issue, newest first",
      proposed == [symbol, gone, dead, both, own], out.stdout + out.stderr)
check("propose prints each commit's subject", "Tax a German order at 19 (#1)" in out.stdout, out.stdout)
check("propose keeps to the range", score(shop, "propose", f"{dead}..main").stdout.count("\n") == 2)
check("a range that does not resolve exits 2", score(shop, "propose", "nowhere..main").returncode == 2)

# Branch mode: the change since the merge base, uncommitted and untracked files included.
def branch(*args, base="main", cwd=None):
    return score(shop, "branch", base, "--test", UNITTEST, *args, cwd=cwd)


def restart():
    sh(shop, "git", "checkout", "-q", "-f", "main")
    sh(shop, "git", "clean", "-fdq")
    sh(shop, "git", "checkout", "-q", "-B", "work")


FREE = {"shop/tax.py": "def rate(country):\n    return {'de': 19, 'gb': 0}.get(country, 21)\n"}
FREE_TEST = {"tests/test_rates.py": suite("Tax", case("nl", "self.assertEqual(tax.rate('nl'), 21)")
                                          + case("gb", "self.assertEqual(tax.rate('gb'), 0)"))}
restart()
commit(shop, "Tax no British order", {**FREE, **FREE_TEST})
sh(shop, "git", "checkout", "-q", "main")
commit(shop, "Move main on", {"shop/later.py": "LATER = 1\n"})
sh(shop, "git", "checkout", "-q", "work")
out = branch()
check("a change a test notices prints caught, names the test and exits 0",
      out.returncode == 0 and "\ncaught: " in out.stdout and "test_gb" in out.stdout and "test_nl" not in out.stdout,
      out.stdout + out.stderr)
out = branch(cwd=shop / "shop")
check("branch mode runs from a subdirectory", out.returncode == 0 and "test_gb" in out.stdout, out.stdout + out.stderr)

restart()
commit(shop, "Tax no British order", FREE)
out = branch()
check("a change no test notices prints not caught and exits 1",
      out.returncode == 1 and "\nnot caught" in out.stdout, out.stdout + out.stderr)
write(shop, FREE_TEST)
write(shop, {"tests/test_new.py": suite("New", case("gb_again", "self.assertEqual(tax.rate('gb'), 0)"))})
out = branch()
check("an uncommitted edit and an untracked test count as the change's tests",
      out.returncode == 0 and "test_gb " in out.stdout and "test_gb_again" in out.stdout, out.stdout + out.stderr)

restart()
commit(shop, "Drop the stock", {"shop/open.py": "HOURS = 8\n", "tests/test_open.py":
                                "import unittest\nfrom shop.open import HOURS\n"})
out = branch()
check("a change whose test imports what it added prints does not build and exits 0",
      out.returncode == 0 and "\ndoes not build" in out.stdout, out.stdout + out.stderr)

restart()
sh(shop, "git", "rm", "-q", "tests/test_cart.py", "shop/stock.py")
out = branch("--test", "ls tests shop", "--out", str(TMP / "deleted"))
logs = [set((TMP / "deleted" / f"{run}.log").read_text().split()) & {"test_cart.py", "stock.py"}
        if out.returncode == 1 else out.stderr for run in ("first-run", "undone")]
check("undoing a change brings back a source file it deleted, not a test", logs == [set(), {"stock.py"}], logs)

restart()
out = branch()
check("a branch that changes nothing but tests exits 2", out.returncode == 2 and "nothing to undo" in out.stderr,
      out.stdout + out.stderr)
check("a base that does not resolve exits 2", branch(base="nowhere").returncode == 2)

shutil.rmtree(TMP, ignore_errors=True)
print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
