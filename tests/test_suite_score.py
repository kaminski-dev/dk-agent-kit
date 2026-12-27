#!/usr/bin/env python3
"""Runs dk:suite-score's `suite-score` command against fixture repos: each outcome of a corpus run, the JSON it writes,
the corpus it proposes from history, branch mode's exit codes, how steady tests are over many runs, the test runners it reads, and that the caller's
checkout, index, branches and worktrees are as they were after every run, a killed one included.

The fixture suites run under Python's own unittest, so no check needs a package; the Go one skips without `go`.
"""
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCORE = ROOT / "plugins" / "dk" / "skills" / "suite-score" / "suite-score"
UNITTEST = f"{sys.executable} -m unittest discover -s tests -t ."
TMP = pathlib.Path(tempfile.mkdtemp(prefix="dk-suite-score-test-")).resolve()
# A git hook's GIT_DIR would send the fixtures' commits to the caller's repo, and its config could sign them.
for name in subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True).stdout.split():
    os.environ.pop(name, None)
os.environ.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
failures = []
sections = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}") + "\n", end="")  # one write, so whole lines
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


def section(*repos):
    """Queues the function for the pool, to run on its own copy of each repo as the repo is now."""
    copies = []
    for d in repos:
        copies.append(pathlib.Path(tempfile.mkdtemp(dir=TMP)))
        shutil.copytree(d, copies[-1], symlinks=True, dirs_exist_ok=True)
    return lambda run: sections.append((run, copies))


def run_section(run, copies):
    try:
        run(*copies)
    except (Exception, SystemExit):  # sh exits
        check(f"{run.__name__} runs to its end", False, traceback.format_exc())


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

@section(shop)
def corpus_outcomes(shop):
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


@section(shop)
def corpus_after_a_rename(shop):
    fixes = TMP / "renamed.txt"
    fixes.write_text(own + "\n")
    out = score(shop, "corpus", str(fixes), "--ref", "main", "--test", UNITTEST)
    check("a fix whose test file was renamed since is still caught only by its own tests",
          f"{own[:9]}  caught only by its own tests" in out.stdout, out.stdout + out.stderr)


# A neighbouring line changed since: git reverts such a fix, and a plain reverse patch would not apply.
@section()
def corpus_after_a_neighbouring_change():
    fixes = TMP / "drift.txt"
    drift = repo({".gitignore": "__pycache__/\n", "shop/__init__.py": "", "tests/__init__.py": "", "shop/cart.py": "",
                  "shop/tax.py": "".join(f"R{i} = {i}\n" for i in range(9))})
    fix = commit(drift, "Raise the rate (#1)", {
        "shop/tax.py": "".join(f"R{i} = {40 if i == 4 else i}\n" for i in range(9)),
        "tests/test_tax.py": suite("Tax", case("r4", "self.assertEqual(tax.R4, 40)"))})
    commit(drift, "Raise another", {"shop/tax.py": "".join(f"R{i} = {({4: 40, 6: 60}).get(i, i)}\n" for i in range(9))})
    fixes.write_text(fix + "\n")
    out = score(drift, "corpus", str(fixes), "--ref", "main", "--test", UNITTEST)
    check("a fix with a neighbouring line changed since still comes off",
          f"{fix[:9]}  caught only by its own tests" in out.stdout, out.stdout + out.stderr)


# propose: a corpus from history.
commit(shop, "Rename a price", {"shop/cart.py": CART, "tests/test_cart.py": ""})
commit(shop, "Say how to pay (#6)", {"docs/pay.md": "Pay.\n", "web/index.html": "web\n"})


@section(shop)
def proposed_corpus(shop):
    out = score(shop, "propose", "main")
    proposed = [line.split(" ")[0] for line in out.stdout.splitlines()]
    check("propose lists the commits that touch tests and code and name an issue, newest first",
          proposed == [symbol, gone, dead, both, own], out.stdout + out.stderr)
    check("propose prints each commit's subject", "Tax a German order at 19 (#1)" in out.stdout, out.stdout)
    check("propose keeps to the range", score(shop, "propose", f"{dead}..main").stdout.count("\n") == 2)
    check("a range that does not resolve exits 2", score(shop, "propose", "nowhere..main").returncode == 2)


# Branch mode: the change since the merge base, uncommitted and untracked files included.
def branch(shop, *args, base="main", cwd=None):
    return score(shop, "branch", base, "--test", UNITTEST, *args, cwd=cwd)


def restart(shop):
    sh(shop, "git", "checkout", "-q", "-f", "main")
    sh(shop, "git", "clean", "-fdq")
    sh(shop, "git", "checkout", "-q", "-B", "work")


FREE = {"shop/tax.py": "def rate(country):\n    return {'de': 19, 'gb': 0}.get(country, 21)\n"}
UNDONE = "grep -q gb shop/tax.py"
FREE_TEST = {"tests/test_rates.py": suite("Tax", case("nl", "self.assertEqual(tax.rate('nl'), 21)")
                                          + case("gb", "self.assertEqual(tax.rate('gb'), 0)"))}


@section(shop)
def branch_outcomes(shop):
    restart(shop)
    commit(shop, "Tax no British order", {**FREE, **FREE_TEST})
    sh(shop, "git", "checkout", "-q", "main")
    commit(shop, "Move main on", {"shop/later.py": "LATER = 1\n"})
    sh(shop, "git", "checkout", "-q", "work")
    out = branch(shop)
    check("a change a test notices prints caught, names the test and exits 0",
          out.returncode == 0 and "\ncaught: " in out.stdout and "test_gb" in out.stdout and "test_nl" not in out.stdout,
          out.stdout + out.stderr)
    out = branch(shop, cwd=shop / "shop")
    check("branch mode runs from a subdirectory", out.returncode == 0 and "test_gb" in out.stdout, out.stdout + out.stderr)

    restart(shop)
    commit(shop, "Tax no British order", FREE)
    out = branch(shop)
    check("a change no test notices prints not caught and exits 1",
          out.returncode == 1 and "\nnot caught" in out.stdout, out.stdout + out.stderr)
    write(shop, FREE_TEST)
    write(shop, {"tests/test_new.py": suite("New", case("gb_again", "self.assertEqual(tax.rate('gb'), 0)"))})
    out = branch(shop)
    check("an uncommitted edit and an untracked test count as the change's tests",
          out.returncode == 0 and "test_gb " in out.stdout and "test_gb_again" in out.stdout, out.stdout + out.stderr)

    restart(shop)
    commit(shop, "Drop the stock", {"shop/open.py": "HOURS = 8\n", "tests/test_open.py":
                                    "import unittest\nfrom shop.open import HOURS\n"})
    out = branch(shop)
    check("a change whose test imports what it added prints does not build and exits 0",
          out.returncode == 0 and "\ndoes not build" in out.stdout, out.stdout + out.stderr)

    restart(shop)
    sh(shop, "git", "rm", "-q", "tests/test_cart.py", "shop/stock.py")
    out = branch(shop, "--test", "ls tests shop", "--out", str(TMP / "deleted"))
    logs = [set((TMP / "deleted" / f"{run}.log").read_text().split()) & {"test_cart.py", "stock.py"}
            if out.returncode == 1 else out.stderr for run in ("first-run", "undone")]
    check("undoing a change brings back a source file it deleted, not a test", logs == [set(), {"stock.py"}], logs)

    restart(shop)
    sh(shop, "git", "rm", "-q", "-r", "web")
    write(shop, {"web": "one file\n"})
    out = branch(shop, "--test", "test -f web || { echo 'FAIL: test_web (a.B.c)'; exit 1; }")
    check("a directory the change replaced with a file is that file in the run with the change",
          out.returncode == 0 and "test_web" in out.stdout and "red already" not in out.stdout, out.stdout + out.stderr)

    restart(shop)
    sh(shop, "git", "rm", "-q", "web/index.html")
    write(shop, {"web": "one file\n"})
    commit(shop, "Make the web a file", {})
    (shop / "web").unlink()
    write(shop, {"web/index.html": "web\n", "web/test_web.txt": "web\n"})
    out = score(shop, "branch", "HEAD", "--test", "test -e web/index.html || { echo 'FAIL: test_web (a.B.c)'; exit 1; }")
    check("a file the change replaced with a directory gives way to the tests in it",
          out.returncode == 0 and "test_web" in out.stdout, out.stdout + out.stderr)


# A link to a directory leads out of the worktree: no run may write or delete through it.
@section()
def branch_with_links():
    outside = TMP / "outside"
    OWNED = {"lib.py": "LIB = 1\n", "test_lib.py": "import unittest\n"}
    linked = repo({"vendor/lib.py": "LIB = 0\n", "vendor/test_lib.py": ""})


    def link():
        shutil.rmtree(linked / "vendor")
        (linked / "vendor").symlink_to(outside)


    def unlink():
        (linked / "vendor").unlink()
        write(linked, {"vendor/lib.py": "LIB = 2\n", "vendor/test_lib.py": "# ours\n"})


    for what, change, command in (("a directory with a link", link, "test -L vendor"),
                                  ("a link with a directory", unlink, "! test -L vendor")):
        write(outside, OWNED)
        change()
        commit(linked, "Replace " + what, {})
        out = score(linked, "branch", "HEAD^", "--test",
                    f"{command} && test -e vendor/test_lib.py || {{ echo 'FAIL: test_vendor (a.B.c)'; exit 1; }}")
        left = {f.name: f.read_text() for f in outside.iterdir()}
        check(f"a change that replaces {what} is in the first run, and the files the link names stay",
              out.returncode != 2 and "red already" not in out.stdout and left == OWNED, (out.stdout + out.stderr, left))


# A fixture is part of the test: were it undone too, a test would go red though the code's part changed nothing it sees.
@section(shop)
def branch_keeps_the_tests(shop):
    restart(shop)
    commit(shop, "Label the cart from a list", {
        "shop/unused.py": "def label():\n    return 'list'\n", "shop/testdata/labels.txt": "cart\n", "shop/label.snap": "cart\n",
        "tests/test_labels.py": "import pathlib, unittest\n\n\nclass Labels(unittest.TestCase):\n" + case(
            "reads", "[pathlib.Path('shop', p).read_text() for p in ('testdata/labels.txt', 'label.snap')]")})
    out = branch(shop)
    check("a fixture under testdata/ and a snapshot stay when the change is undone",
          out.returncode == 1 and "\nnot caught" in out.stdout, out.stdout + out.stderr)

    restart(shop)
    out = branch(shop)
    check("a branch that changes nothing but tests exits 2", out.returncode == 2 and "nothing to undo" in out.stderr,
          out.stdout + out.stderr)
    check("a base that does not resolve exits 2", branch(shop, base="nowhere").returncode == 2)


# The Maven and Gradle layout: the test and its resource stay, the code goes (#277).
@section()
def branch_in_a_jvm_layout():
    java = repo({"src/main/java/shop/Tax.java": "class Tax { int rate = 21; }\n"})
    commit(java, "Tax a German order at 19", {
        "src/main/java/shop/Tax.java": "class Tax { int rate = 19; }\n",
        "src/test/java/shop/TaxTest.java": "class TaxTest { }\n", "src/test/resources/rate.txt": "19\n"})
    out = score(java, "branch", "HEAD^", "--test",
                "test -e src/test/java/shop/TaxTest.java || exit 0; grep -qf src/test/resources/rate.txt "
                "src/main/java/shop/Tax.java || { echo 'FAIL: test_rate (shop.TaxTest)'; exit 1; }")
    check("the tests under src/test/ stay when the change under src/main/ is undone",
          out.returncode == 0 and "\ncaught: 1 failing" in out.stdout, out.stdout + out.stderr)


# The per-part pass (#279): each hunk undone on its own. The two lines are close enough for `git diff` to show one hunk.
BILL = "def total(prices):\n    return sum({0})\n\n\ndef rate(country):\n    return {1}\n"
bill = repo({".gitignore": "__pycache__/\n", "shop/__init__.py": "", "tests/__init__.py": "",
             "shop/bill.py": BILL.format("prices", "21")})
KNOWN = ("p for p in prices if p", "{'de': 19}.get(country, 21)")


def bill_test(*cases):
    return "import unittest\nfrom shop import bill\n\n\nclass Bill(unittest.TestCase):\n" + "".join(cases)


def parts(d, *args, test=UNITTEST):
    """Branch mode against the last commit, with its lines about the parts: all after the whole change's outcome."""
    out = score(d, "branch", "HEAD^", "--test", test, *args)
    after = out.stdout.partition("\ncaught: ")[2].splitlines()[1:]
    return out, [line.split("; ")[0] for line in after if re.match("(not )?caught: |does not build: |no ", line)]


MISSING = case("missing", "self.assertEqual(bill.total([1, None]), 1)")
GERMAN = case("de", "self.assertEqual(bill.rate('de'), 19)")
RED = "{ echo 'FAIL: test_rate (a.B.c)'; exit 1; }"


@section(bill)
def parts_of_a_file(bill):
    commit(bill, "Bill a German order", {"shop/bill.py": BILL.format(*KNOWN), "tests/test_bill.py": bill_test(GERMAN)})
    out, named = parts(bill)
    check("of two hunks, the one no test notices is named by its file and lines, and the exit code is 1",
          out.returncode == 1 and named == ["not caught: shop/bill.py:2-2", "caught: shop/bill.py:6-6"],
          out.stdout + out.stderr)

    out, named = parts(bill, "--no-parts")
    check("--no-parts undoes the whole change only", out.returncode == 0 and not named
          and out.stdout.splitlines()[-1].startswith("caught: 1 failing only with the change undone; "),
          out.stdout + out.stderr)

    sh(bill, "git", "reset", "-q", "--hard", "HEAD^")
    commit(bill, "Bill a German order", {"shop/bill.py": BILL.format(*KNOWN), "tests/test_bill.py": bill_test(MISSING, GERMAN)})
    out, named = parts(bill)
    check("with both hunks tested, each is caught and the exit code is 0",
          out.returncode == 0 and named == ["caught: shop/bill.py:2-2", "caught: shop/bill.py:6-6"]
          and out.stdout.splitlines()[-1] == "parts: 2 caught", out.stdout + out.stderr)
    check("a caught part names a test that notices it", "caught: shop/bill.py:2-2; 1 failing, test_missing " in out.stdout,
          out.stdout)

    # A definition and its use: neither works without the other, and only the third hunk has no test.
    sh(bill, "git", "reset", "-q", "--hard", "HEAD^")
    commit(bill, "Read the rates from a table", {
        "shop/bill.py": "RATES = {'de': 19}\n" + BILL.format(KNOWN[0], "RATES.get(country, 21)"),
        "tests/test_bill.py": bill_test(GERMAN)})
    out, named = parts(bill, "--setup", "grep -q '^RATES' shop/bill.py || ! grep -q RATES shop/bill.py")
    check("a hunk that does not build alone is neither caught nor not caught", out.returncode == 1 and named == [
          "does not build: shop/bill.py:1-1", "not caught: shop/bill.py:3-3", "caught: shop/bill.py:7-7"]
          and out.stdout.splitlines()[-1] == "parts: 1 caught, 1 not caught, 1 does not build", out.stdout + out.stderr)
    write(bill, {"shop/bill.py": "RATES = {'de': 19}\n" + BILL.format("prices", "RATES.get(country, 21)")})
    out, named = parts(bill, "--setup", "grep -q '^RATES' shop/bill.py || ! grep -q RATES shop/bill.py")
    check("a hunk that does not build alone leaves the exit code 0", out.returncode == 0 and named == [
          "does not build: shop/bill.py:1-1", "caught: shop/bill.py:7-7"], out.stdout + out.stderr)

    # A part whose run says nothing is unknown, so exit 0 may not hide it.
    write(bill, {"shop/bill.py": BILL.format(*KNOWN)})
    out, named = parts(bill, test=f"grep -q 19 shop/bill.py || {RED}; grep -q 'if p' shop/bill.py || exit 3")
    check("a part whose run is red and names no test is no result, and the exit code is 2", out.returncode == 2 and named == [
          "no result: shop/bill.py:2-2", "caught: shop/bill.py:6-6"], out.stdout + out.stderr)
    (TMP / "chance").unlink(missing_ok=True)
    out, named = parts(bill, test=f"grep -q 19 shop/bill.py || {RED}; "
                                  f"grep -q 'if p' shop/bill.py || test -e {TMP}/chance || {{ touch {TMP}/chance; "
                                  "echo 'FAIL: test_total (a.B.c)'; exit 1; }")
    check("a part whose test is red once and green in the next run is not caught", out.returncode == 1 and named == [
          "not caught: shop/bill.py:2-2", "caught: shop/bill.py:6-6"], out.stdout + out.stderr)

    # One part is the whole change, whose run is done.
    write(bill, {"shop/bill.py": BILL.format("prices", KNOWN[1])})
    runs = TMP / "runs"
    out, named = parts(bill, test=f"echo >> {runs}; {UNITTEST}")
    check("a change of one hunk is not run again", out.returncode == 0 and named == ["caught: shop/bill.py:6-6"]
          and runs.read_text().count("\n") == 3, (out.stdout + out.stderr, runs.read_text()))

    # A run of an hour must not mix in what is edited meanwhile, such as the missing test being written.
    write(bill, {"shop/bill.py": BILL.format(*KNOWN)})
    out = subprocess.run([sys.executable, "-I", str(SCORE), "branch", "HEAD^", "--test",
                          f"echo '# edited' > {bill}/shop/bill.py; rm -f {bill}/tests/test_bill.py; {UNITTEST}"],
                         cwd=bill, capture_output=True, text=True, env={**os.environ, "TMPDIR": str(TMP)})
    check("an edit made while the runs go on is not part of them", "\ncaught: shop/bill.py:6-6; 1 failing" in out.stdout
          and out.returncode == 1, out.stdout + out.stderr)
    sh(bill, "git", "checkout", "-q", "HEAD", ".")


# The parts that are no edited lines: a new file, a deleted one, removed lines, a mode, a binary file.
@section()
def parts_of_each_kind():
    kinds = repo({"gone.txt": "a\nb\n", "cut.txt": "1\n2\n3\n4\n", "run.sh": "one\n", "logo.bin": "\0one", "same.sh": "one\n"})
    (kinds / "gone.txt").unlink()
    write(kinds, {"cut.txt": "1\n4\n", "run.sh": "two\n", "logo.bin": "\0two", "new.txt": "x\ny\nz\n", "test_it": ""})
    for name in ("run.sh", "same.sh"):
        (kinds / name).chmod(0o755)
    commit(kinds, "Change a bit of everything", {})
    SHOW = r"""for f in *; do printf '%s %s %s\n' $f "$(test -x $f && echo x || echo -)" "$(od -An -c $f | tr -d ' \n')"; done; """
    out, named = parts(kinds, "--out", str(TMP / "kinds"), test=f"{SHOW} test -e gone.txt && test ! -e new.txt && {RED} || exit 0")
    trees = [set((TMP / "kinds" / f"{run}.log").read_text().splitlines())
             for run in ("first-run", *(f"part-{n}" for n in range(1, len(named) + 1)))]
    check("each kind of part is named, and undone alone it leaves the rest of the change as it is", dict(zip(
          (line[len("not caught: "):] for line in named), ((trees[0] - t, t - trees[0]) for t in trees[1:]))) == {
          "cut.txt:2-3 before the change": ({r"cut.txt - 1\n4\n"}, {r"cut.txt - 1\n2\n3\n4\n"}),
          "gone.txt:1-2 before the change": (set(), {r"gone.txt - a\nb\n"}),
          "logo.bin": ({r"logo.bin - \0two"}, {r"logo.bin - \0one"}),
          "new.txt:1-3": ({r"new.txt - x\ny\nz\n"}, set()),
          "run.sh:1-1": ({r"run.sh x two\n"}, {r"run.sh x one\n"}),
          "run.sh (its mode)": ({r"run.sh x two\n"}, {r"run.sh - two\n"}),
          "same.sh": ({r"same.sh x one\n"}, {r"same.sh - one\n"})}, out.stdout + out.stderr)


# Over the limit: per file. One file's 20 lines are tested, the other's one is not.
@section()
def parts_over_the_limit():
    wide = repo({"many.txt": "".join(f"a{n}\n-\n" for n in range(20)), "one.txt": "a\n"})
    commit(wide, "Change 21 places", {"many.txt": "".join(f"b{n}\n-\n" for n in range(20)), "one.txt": "b\n", "test_it": ""})
    MANY = f"grep -q a many.txt && {RED}; exit 0"
    out, named = parts(wide, test=MANY)
    check("a change of 21 hunks is undone per file, and the output says so", out.returncode == 1 and named == [
          "caught: many.txt", "not caught: one.txt"] and "21 hunks, over the limit of 20" in out.stdout, out.stdout + out.stderr)
    out, named = parts(wide, "--max-hunks", "21", test=MANY)
    check("--max-hunks moves the limit", len(named) == 21 and named[0] == "caught: many.txt:1-1"
          and named[-1] == "not caught: one.txt:1-1" and "over the limit" not in out.stdout, out.stdout + out.stderr)
    check("a --max-hunks that is no count exits 2", parts(wide, "--max-hunks", "-1", test=MANY)[0].returncode == 2)


# A red that is no test noticing the change.
@section(shop)
def reds_that_do_not_count(shop):
    fixes = TMP / "flaky.txt"
    restart(shop)
    commit(shop, "Tax no British order", {**FREE, "tests/test_red.py": suite("Red", case("always", "self.fail()"))})
    out = branch(shop)
    check("a test red before anything is undone notices nothing",
          out.returncode == 1 and "never counted: test_always" in out.stdout, out.stdout + out.stderr)
    for what, command, says in (
        ("a test command that fails before anything is undone", "exit 3", "names no failing test"),
        ("tests that do not build before anything is undone",
         "touch tests/test_x.py; echo import nothing > tests/test_x.py; " + UNITTEST, "do not build"),
    ):
        out = branch(shop, "--test", command)
        check(f"{what} exits 2", out.returncode == 2 and says in out.stderr, out.stdout + out.stderr)

    # A red that would give `caught` counts only when it comes back (#252).
    restart(shop)
    flake = f"import os, unittest\nfrom shop import tax\n\n\nclass Flaky(unittest.TestCase):\n" + case(
        "flaky", f"self.assertTrue(tax.rate('gb') == 0 or os.path.exists({str(TMP / 'flaked')!r}) or "
                 f"open({str(TMP / 'flaked')!r}, 'w').close())")
    commit(shop, "Tax no British order", {**FREE, "tests/test_flaky.py": flake})
    out = branch(shop)
    check("a test red in one undone run and green in the next notices nothing",
          out.returncode == 1 and "red once, so never counted: test_flaky" in out.stdout, out.stdout + out.stderr)
    out = branch(shop, "--test", f"{UNDONE} && exit 0; t=a; test -e {TMP}/first && t=b; touch {TMP}/first; "
                                 "echo \"FAIL: test_$t (a.B.c)\"; exit 1")
    check("two tests, each red in one undone run only, notice nothing",
          out.returncode == 1 and "\nnot caught: " in out.stdout, out.stdout + out.stderr)
    (TMP / "flaked").unlink(missing_ok=True)
    lone = commit(shop, "Tax no Irish order (#7)", {
        "shop/tax.py": FREE["shop/tax.py"].replace("'gb': 0", "'gb': 0, 'ie': 0"),
        "tests/test_flaky.py": flake.replace("'gb'", "'ie'"),
        "tests/test_ie.py": suite("Ie", case("ie", "self.assertEqual(tax.rate('ie'), 0)"))})
    commit(shop, "Move the flaky test", {"tests/test_elsewhere.py": flake.replace("'gb'", "'ie'"), "tests/test_flaky.py": ""})
    fixes.write_text(lone + "\n")
    out = score(shop, "corpus", str(fixes), "--ref", "HEAD", "--test", UNITTEST)
    check("a flaky test elsewhere leaves a fix caught only by its own tests",
          f"{lone[:9]}  caught only by its own tests" in out.stdout, out.stdout + out.stderr)
    (TMP / "flaked").unlink(missing_ok=True)
    alone = commit(shop, "Tax no Greek order (#8)", {
        "shop/tax.py": FREE["shop/tax.py"].replace("'gb': 0", "'gb': 0, 'ie': 0, 'gr': 0"),
        "tests/test_flaky.py": flake.replace("'gb'", "'gr'")})
    fixes.write_text(alone + "\n")
    out = score(shop, "corpus", str(fixes), "--ref", "HEAD", "--test", UNITTEST)
    check("a fix whose own test is red once and green in the next run is not caught",
          f"{alone[:9]}  not caught" in out.stdout, out.stdout + out.stderr)


@section(shop)
def runs_that_fail_or_end(shop):
    fixes = TMP / "bad.txt"
    restart(shop)
    commit(shop, "Tax no British order", FREE)
    out = branch(shop, "--test", f"{UNDONE} || exit 3")
    check("a run red without a test to name is no result and exits 2",
          out.returncode == 2 and "\nno result: " in out.stdout, out.stdout + out.stderr)
    began = time.monotonic()
    out = branch(shop, "--test", f"{UNDONE} || sleep 60", "--timeout", "2")
    check("a run past its timeout is no result and is ended", out.returncode == 2 and "\nno result: " in out.stdout
          and time.monotonic() - began < 30, out.stdout + out.stderr)
    out = branch(shop, "--setup", "cp shop/tax.py built", "--test", "grep -q gb built || { echo 'FAIL: test_built (a.B.c)'; exit 1; }")
    check("the setup runs in each worktree, after the undoing",
          out.returncode == 0 and "test_built" in out.stdout, out.stdout + out.stderr)
    out = branch(shop, "--setup", UNDONE)
    check("a setup that fails only with the change undone does not build",
          out.returncode == 0 and "\ndoes not build: " in out.stdout, out.stdout + out.stderr)
    out = branch(shop, "--setup", "exit 1")
    check("a setup that fails before anything is undone exits 2",
          out.returncode == 2 and "the setup failed" in out.stderr, out.stdout + out.stderr)
    out = branch(shop, "--out", str(shop / "out"))
    check("an --out in the checkout is refused", out.returncode == 2 and "--out" in out.stderr, out.stdout + out.stderr)

    # Exit 1 says no test notices, so bad input never ends on it.
    check("a --fail-line that is no regex exits 2", branch(shop, "--fail-line", "(").returncode == 2)
    check("a fixes file that is not there exits 2",
          score(shop, "corpus", str(TMP / "none.txt"), "--test", UNITTEST).returncode == 2)
    for what, text in (("a commit that does not resolve", b"nowhere\n"), ("a fixes file that is not UTF-8", b"\xff\n")):
        fixes.write_bytes(text)
        check(f"{what} exits 2",
              score(shop, "corpus", str(fixes), "--ref", "main", "--test", UNITTEST).returncode == 2)

    # A killed run leaves no worktree either, nor the process its test command started.
    marker = TMP / "sleeper"
    slow = repo({"a.txt": "a\n"})
    sh(slow, "git", "config", "filter.slow.smudge", f"echo $$ > {marker}; sleep 20; cat")
    (slow / ".git/info/attributes").write_text("a.txt filter=slow\n")
    write(slow, {"b.txt": "b\n"})
    for when, d in (("git checks the worktree out", slow), ("the tests run", shop)):
        marker.unlink(missing_ok=True)
        before = state(d)
        run = subprocess.Popen([sys.executable, "-I", str(SCORE), "branch", "main", "--test",
                                f"echo $$ > {marker}; sleep 60; true"], cwd=d, env={**os.environ, "TMPDIR": str(TMP)},
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + 30
        while not (marker.exists() and marker.read_text().strip()) and time.monotonic() < deadline:
            time.sleep(0.05)
        listed = sh(d, "git", "worktree", "list").count("\n") + 1
        run.send_signal(signal.SIGTERM)
        run.wait(30)
        check(f"a run holds one worktree while {when}, and none after a SIGTERM", listed == 2 and state(d) == before,
              f"{listed} worktrees during, then {state(d)}")
    alive = subprocess.run(["ps", "-o", "stat=", "-p", marker.read_text().strip()], capture_output=True, text=True).stdout
    check("a SIGTERM ends the test command", not alive.strip() or alive.startswith("Z"), alive)
    branch(shop, "--test", f"sleep 60 & echo $! > {marker}")
    alive = subprocess.run(["ps", "-o", "stat=", "-p", marker.read_text().strip()], capture_output=True, text=True).stdout
    check("a server the tests leave running ends with its run", not alive.strip() or alive.startswith("Z"), alive)


# steady: the tests run many times on the change as it is (#280). The fixture's test is red in every third run.
def steady(d, *args):
    return score(d, "steady", "main", "--test", UNITTEST, *args)


def last(out):
    return (out.stdout.splitlines() or [""])[-1]


third = TMP / "third-run"
waits = repo({".gitignore": "__pycache__/\n", "shop/__init__.py": "", "tests/__init__.py": "", "shop/cart.py": CART,
              "shop/tax.py": TAX, "tests/test_cart.py": suite("Cart", case("adds", "self.assertTrue(cart)"))})
sh(waits, "git", "checkout", "-q", "-b", "work")
commit(waits, "Tax a German order at 19", {"shop/tax.py": "def rate(country):\n    return 19\n"})
write(waits, {"tests/test_wait.py": f"import pathlib\n{suite('Wait', '')}    def test_third(self):\n"
                                    f"        runs = pathlib.Path({str(third)!r})\n"
                                    "        runs.write_text(runs.read_text() + 'x' if runs.exists() else 'x')\n"
                                    "        self.assertEqual(tax.rate('de'), 19)\n"
                                    "        self.assertTrue(len(runs.read_text()) % 3)\n"})


@section(waits)
def steady_outcomes(waits):
    out = steady(waits)
    check("a test red in every third run is not steady, named with its count, and exits 1",
          out.returncode == 1 and last(out) == "not steady: test_third (tests.test_wait.Wait.test_third) red in 6 of 20 runs",
          out.stdout + out.stderr)
    check("it ran 20 times, on the uncommitted test and the committed change", third.read_text() == "x" * 20, out.stdout)

    third.unlink()
    out = steady(waits, "--runs", "2")
    check("a test green in every run is steady and exits 0", (out.returncode, last(out)) == (0, "steady: 2 of 2 runs green"),
          out.stdout + out.stderr)


def counting(waits, command, *args):
    """steady on a command that knows its run's number as $n: the result, and how often it ran."""
    counted = TMP / f"{waits.name}-counted"
    counted.unlink(missing_ok=True)
    out = steady(waits, "--test", f"echo x >> {counted}; n=$(wc -l < {counted}); {command}", *args)
    return out, counted.read_text().count("x") if counted.exists() else 0


@section(waits)
def steady_counts(waits):
    for args, times in (((), 20), (("--runs", "5"), 5)):
        out, ran = counting(waits, "true", *args)
        check(f"steady {' '.join(args) or 'by default'} runs {times} times",
              (out.returncode, ran, last(out)) == (0, times, f"steady: {times} of {times} runs green"), out.stdout + out.stderr)
    check("steady refuses to run no time", steady(waits, "--runs", "0").returncode == 2)
    RED = "echo 'FAIL: test_{0} (a.B.test_{0})'"
    out, ran = counting(waits, f"[ $n = 2 ] && {RED.format('a')}; [ $n -gt 1 ] || exit 0; {RED.format('b')}; exit 1", "--runs", "3")
    check("each unsteady test gets its line, the one red most often last", out.returncode == 1 and out.stdout.endswith(
        "\nnot steady: test_a (a.B.test_a) red in 1 of 3 runs\nnot steady: test_b (a.B.test_b) red in 2 of 3 runs\n"),
          out.stdout + out.stderr)


@section(waits)
def steady_without_a_result(waits):
    for what, command, args, why in (
        ("red and names no test", "[ $n != 2 ]", (), "run 2 of 20 went red and named no test"),
        ("does not finish", "[ $n != 2 ] || sleep 60", ("--timeout", "1"), "run 2 of 20 did not finish in 1.0 s"),
        ("does not build", "[ $n != 2 ] || { printf 'FAIL\\ta/b [build failed]\\n'; exit 1; }", (),
         "tests do not build in run 2 of 20: a/b"),
        ("answers from go test's cache", "[ $n != 2 ] || printf 'ok  \\ta/b\\t(cached)\\n'", (),
         "run 2 of 20 did not run a/b again"),
        ("answers from Gradle's outputs", "[ $n != 2 ] || echo '> Task :a:b:test UP-TO-DATE'", (),
         "run 2 of 20 did not run :a:b:test again"),
        ("answers from Gradle's build cache", "[ $n != 2 ] || echo '> Task :integrationTest FROM-CACHE'", (),
         "run 2 of 20 did not run :integrationTest again"),
        ("runs no go test", "[ $n != 2 ] || printf 'ok  \\ta/b\\t0.002s [no tests to run]\\n?   \\ta/c\\t[no test files]\\n'", (),
         "run 2 of 20 ran no test: ok  \ta/b\t0.002s [no tests to run]"),
        ("runs no Gradle test", "[ $n != 2 ] || echo '> Task :a:test NO-SOURCE'", (),
         "run 2 of 20 ran no test: > Task :a:test NO-SOURCE"),
        ("runs no Maven test", "[ $n != 2 ] || echo '[INFO] No tests to run.'", (),
         "run 2 of 20 ran no test: [INFO] No tests to run."),
        ("skips every Maven test", "[ $n != 2 ] || echo '[WARNING] Tests run: 3, Failures: 0, Errors: 0, Skipped: 3'", (),
         "run 2 of 20 ran no test: [WARNING] Tests run: 3, Failures: 0, Errors: 0, Skipped: 3"),
        ("runs no unittest test, before Python 3.12", "[ $n != 2 ] || printf 'Ran 0 tests in 0.000s\\n\\nOK\\n'", (),
         "run 2 of 20 ran no test: Ran 0 tests in 0.000s"),
        ("skips every unittest test", "[ $n != 2 ] || printf 'Ran 1 test in 0.000s\\n\\nOK (skipped=1)\\n'", (),
         "run 2 of 20 ran no test: Ran 1 test in 0.000s OK (skipped=1)"),
        ("names a red test beside a package that does not build",
         "[ $n != 2 ] || { echo 'FAIL: test_a (a.B.test_a)'; printf 'FAIL\\ta/b [build failed]\\n'; exit 1; }", (),
         "tests do not build in run 2 of 20: a/b"),
        ("names a red test beside a cached package",
         "[ $n != 2 ] || { echo 'FAIL: test_a (a.B.test_a)'; printf 'ok  \\ta/b\\t(cached)\\n'; exit 1; }", (),
         "run 2 of 20 did not run a/b again"),
        ("runs no Vitest test", "[ $n != 2 ] || printf '\\033[2m      Tests \\033[22m \\033[33m1 skipped\\033[39m (1)\\n'", (),
         "run 2 of 20 ran no test: Tests  1 skipped (1)"),
        ("finds no Vitest file", "[ $n != 2 ] || echo 'No test files found, exiting with code 0'", (),
         "run 2 of 20 ran no test: No test files found, exiting with code 0"),
        ("skips every bun test", "[ $n != 2 ] || printf ' 0 pass\\n 2 skip\\n 0 fail\\n'", (), "run 2 of 20 ran no test: 0 pass"),
    ):
        out, ran = counting(waits, command, *args)
        check(f"a run that {what} is no result, ends the runs and exits 2", (out.returncode, ran) == (2, 2)
              and last(out).startswith(f"no result: {why}"), out.stdout + out.stderr)


@section(waits)
def steady_with_a_result(waits):
    out, ran = counting(waits, "printf '> Task :compileTestJava UP-TO-DATE\\n> Task :testClasses UP-TO-DATE\\n> Task :test\\n'",
                        "--runs", "2")
    check("a Gradle run that only skips compiling is a run", out.returncode == 0, out.stdout + out.stderr)
    for what, empty, ran_one in (
        ("go package", "ok  \\ta/b\\t0.1s [no tests to run]", "ok  \\ta/c\\t0.1s\\tcoverage: 9.1%% of statements"),
        ("Gradle task", "> Task :a:test NO-SOURCE", "> Task :b:test"),
        ("Maven module", "[INFO] No tests to run.", "[INFO] Tests run: 3, Failures: 0, Errors: 0, Skipped: 0"),
        ("Maven module", "[WARNING] Tests run: 3, Failures: 0, Errors: 0, Skipped: 3",
         "[WARNING] Tests run: 13, Failures: 0, Errors: 0, Skipped: 3"),
        ("unittest call", "Ran 0 tests in 0.000s", "Ran 1 test in 0.000s"),
        ("unittest call", "Ran 1 test in 0.000s\\n\\nOK (skipped=1)", "Ran 11 tests in 0.000s\\n\\nOK (skipped=1)"),
        ("Vitest project", "      Tests  2 skipped (2)", "      Tests  \\033[32m1 passed\\033[39m | 1 skipped (2)"),
        ("go package", "?   \\ta/b\\t[no test files]", " 3 pass"),
    ):
        out, ran = counting(waits, f"printf '{empty}\\n{ran_one}\\n'", "--runs", "2")
        check(f"a {what} without a test beside one with tests is a run", out.returncode == 0, out.stdout + out.stderr)
    out, ran = counting(waits, "[ -f built ] || exit 1", "--runs", "3", "--setup", "[ ! -f built ] && touch built")
    check("the setup runs once, before the first run", (out.returncode, ran) == (0, 3), out.stdout + out.stderr)
    out = steady(waits, "--setup", "exit 1")
    check("a setup that fails is no result and exits 2",
          out.returncode == 2 and last(out).startswith("no result: the setup failed"), out.stdout + out.stderr)


# What each runner prints when a test fails, and when one does not compile or load.
RUNNERS = (
    ("Vitest", " RUN  v4.1.8 $PWD/web\n\n FAIL  src/list.test.tsx > the list > sorts by name\nAssertionError: no\n",
     ["src/list.test.tsx > the list > sorts by name  [web/src/list.test.tsx]"]),
    ("Vitest with a project and colour",
     " RUN  v4.1.8 $PWD/web\n\033[41m FAIL \033[49m \033[30m\033[46m node \033[49m\033[39m src/list.test.tsx\033[2m > \033[22msorts\n",
     ["src/list.test.tsx > sorts  [web/src/list.test.tsx]"]),
    ("Vitest with a describe named after a file", " RUN  v4.1.8 $PWD/web\n\n FAIL  src/list.test.tsx > src/list.ts > sorts\n",
     ["src/list.test.tsx > src/list.ts > sorts  [web/src/list.test.tsx]"]),
    ("Vitest, a file that does not load", " FAIL  src/list.test.tsx [ src/list.test.tsx ]\nError: Cannot find module\n", None),
    ("bun test", "src/list.test.tsx:\nerror: expect(received).toBe(expected)\n(fail) the list > sorts [4.40ms]\n",
     ["src/list.test.tsx > the list > sorts  [admin/src/list.test.tsx, web/src/list.test.tsx]"]),
    ("bun test, a file that does not load",
     "src/list.test.tsx:\n\n# Unhandled error between tests\n-------\nSyntaxError: Export named 'x' not found\n", None),
    ("go test's timeout as Go 1.22 prints it",
     "panic: test timed out after 2s\nrunning tests:\n\tTestClock (2s)\n\tTestClock/ticks (2s)\n\n"
     "goroutine 17 [running]:\nFAIL\texample.com/app/bill\t2.01s\nFAIL\n",
     ["example.com/app/bill TestClock  [bill/clock_test.go]"]),
    ("go test's timeout as Go 1.26 prints it",
     "panic: test timed out after 2s\n\trunning tests:\n\t\tTestClock (2s)\n\t\tTestClock/ticks (2s)\n\n"
     "goroutine 17 [running]:\nFAIL\texample.com/app/bill\t2.01s\nFAIL\n",
     ["example.com/app/bill TestClock  [bill/clock_test.go]"]),
    ("go test in a module below the root", "--- FAIL: TestClock (0.00s)\nFAIL\nFAIL\texample.com/api/tax\t0.01s\nFAIL\n",
     ["example.com/api/tax TestClock  [backend/tax/clock_test.go]"]),
    ("go test in a module that shares its name with a directory",
     "--- FAIL: TestClock (0.00s)\nFAIL\nFAIL\texample.com/app\t0.01s\nFAIL\n",
     ["example.com/app TestClock  [clock_test.go]"]),
)


commit(shop, "Start two Go modules", {"go.mod": "module example.com/app\n", "backend/go.mod": "module example.com/api\n"})


@section(shop)
def runner_outputs(shop):
    restart(shop)
    commit(shop, "Add the web apps", {
        "web/src/list.test.tsx": "", "admin/src/list.test.tsx": "",
        **{f"{d}clock_test.go": "package clock\n\nfunc TestClock(t *testing.T) {}\n"
           for d in ("", "app/", "bill/", "backend/tax/")}, **FREE})
    for name, output, failing in RUNNERS:
        script = TMP / "runner.sh"
        script.write_text(f"{UNDONE} && exit 0\nprintf '%b' \"{output}\"\nexit 1\n".replace("\033", "\\033"))
        out = branch(shop, "--test", f"sh {script}")
        want = "caught: 1 " if failing else "does not build: "
        check(f"{name}: {want.strip()}", out.returncode == 0 and f"\n{want}" in out.stdout
              and all(f"    {f}\n" in out.stdout for f in failing or ()), out.stdout + out.stderr)
    out = branch(shop, "--test", f"{UNDONE} || {{ echo 'not ok 4 - taxes (web/src/list.test.tsx)'; exit 1; }}",
                 "--fail-line", r"^not ok \d+ - (?P<test>\S+) \((?P<file>\S+)\)")
    check("--fail-line reads a runner the command does not know",
          out.returncode == 0 and "    taxes  [web/src/list.test.tsx]\n" in out.stdout, out.stdout + out.stderr)


# Gradle and Maven, from recorded logs: a shop of three modules (JUnit 4, JUnit 5, TestNG) run by Gradle 9.9.4 and Maven
# 3.9.16 on JDK 21, with Surefire 3.5.4 and, in surefire-2-red.log, 2.22.2. Only the project's path is replaced, by
# /work/shop. The fixture repo has the files of that shop.
LOGS = ROOT / "tests" / "fixtures" / "suite_score"
JVM_TESTS = {f"{m}/src/test/java/com/example/{m}/{c}Test.java": "// a test\n" for m, classes in (
    ("junit4", ("Tax", "Table", "Start")), ("jupiter", ("Tax", "Odd", "Setup")), ("testng", ("Tax",))) for c in classes}
JVM_CODE = {f"{m}/src/main/java/com/example/{m}/Tax.java": "// 21\n" for m in ("junit4", "jupiter", "testng")}
jvm = repo({**JVM_CODE, **JVM_TESTS})
jvm_fix = commit(jvm, "Tax a German order at 19 (#1)", {path: "// 19\n" for path in (*JVM_CODE, *JVM_TESTS)})


def replay(jvm, log):
    """Branch mode on a fix whose undone run prints the recorded log, with the exit code its build had."""
    code = 0 if log.endswith("-green") else 1
    return score(jvm, "branch", "HEAD^", "--no-parts", "--test", f"grep -q 19 junit4/src/main/java/com/example/junit4/Tax.java || "
                                                   f"{{ cat {LOGS / log}.log; exit {code}; }}")


def in_file(module, name, tests):
    return [f"{test}  [{module}/src/test/java/com/example/{module}/{name}Test.java]" for test in tests]


@section(jvm)
def jvm_logs(jvm):
    for log, failing in (
        ("gradle-red", [
            *in_file("junit4", "Start", ["StartTest > classMethod"]), *in_file("junit4", "Table", ["TableTest > rate"]),
            *in_file("junit4", "Tax", ["TaxTest > german", "TaxTest > unknown"]),
            *in_file("jupiter", "Odd", ["OddTest > info(TestInfo)", "OddTest > again() > repetition 1 of 2",
                                        "OddTest > again() > repetition 2 of 2", "OddTest > a rate (low) is > 0"]),
            "Tax > initializationError",  # a @DisplayName: no test file has it, and the code's Tax.java is none
            *in_file("jupiter", "Tax", ["TaxTest > german()", "TaxTest > unknown()", "TaxTest > table(String, int)",
                                        "TaxTest > Low > a German order is low"]),
            *in_file("testng", "Tax", [f"com.example.testng.TaxTest > {t}" for t in ("german", "table", "unknown")])]),
        ("maven-red", [
            *in_file("jupiter", "Tax", [f"com.example.jupiter.TaxTest.{t}" for t in ("german", "unknown", "table", "isLow")]),
            *in_file("jupiter", "Setup", ["com.example.jupiter.SetupTest"]),
            *in_file("jupiter", "Odd", [f"com.example.jupiter.OddTest.{t}" for t in ("info(TestInfo)", "again", "shown")]),
            *in_file("junit4", "Tax", ["com.example.junit4.TaxTest.german", "com.example.junit4.TaxTest.unknown"]),
            *in_file("junit4", "Table", ["com.example.junit4.TableTest.rate"]),
            *in_file("junit4", "Start", ["com.example.junit4.StartTest"]),
            *in_file("testng", "Tax", [f"com.example.testng.TaxTest.{t}" for t in ("german", "table", "unknown")])]),
        ("surefire-2-red", [
            *in_file("jupiter", "Tax", [f"com.example.jupiter.TaxTest.{t}" for t in ("german", "unknown", "table", "isLow")]),
            *in_file("jupiter", "Setup", ["com.example.jupiter.SetupTest"]),
            *in_file("jupiter", "Odd", [f"com.example.jupiter.OddTest.{t}" for t in ("info{TestInfo}", "again", "shown")]),
            *in_file("junit4", "Tax", ["com.example.junit4.TaxTest.german", "com.example.junit4.TaxTest.unknown"]),
            *in_file("junit4", "Table", ["com.example.junit4.TableTest.rate"]),
            *in_file("junit4", "Start", ["com.example.junit4.StartTest"]),
            *in_file("testng", "Tax", [f"com.example.testng.TaxTest.{t}" for t in ("german", "table", "unknown")])]),
    ):
        out = replay(jvm, log)
        named = [line[4:] for line in out.stdout.splitlines() if line.startswith("    ")]
        check(f"{log}: the failing tests with their files", out.returncode == 0 and named == failing, out.stdout + out.stderr)

    for log, says, code in (("gradle-compile-main", "does not build: ", 0), ("gradle-compile-test", "does not build: ", 0),
                            ("maven-compile-main", "does not build: ", 0), ("maven-compile-test", "does not build: ", 0),
                            ("gradle-green", "not caught: ", 1), ("maven-green", "not caught: ", 1)):
        out = replay(jvm, log)
        check(f"{log}: {says[:-2]}, and no failing test", out.returncode == code and f"\n{says}" in out.stdout
              and "\n    " not in out.stdout, out.stdout + out.stderr)


# The fix touched every failing class but one, then every one. JVM_CODE is all the fix has that is no test.
@section(jvm)
def jvm_corpus(jvm):
    fixes = TMP / "jvm.txt"
    partly = commit(jvm, "Tax a Dutch order at 9 (#2)", {
        path: "// 19, 9\n" for path in (*JVM_CODE, *JVM_TESTS) if not path.endswith("StartTest.java")})
    fully = commit(jvm, "Tax a Greek order at 24 (#3)", {path: "// 19, 9, 24\n" for path in (*JVM_CODE, *JVM_TESTS)})
    for fix, rate, outcome in ((partly, "9", "caught"), (fully, "24", "caught only by its own tests")):
        fixes.write_text(fix + "\n")
        out = score(jvm, "corpus", str(fixes), "--ref", fix, "--test",
                    f"grep -q ', {rate}' junit4/src/main/java/com/example/junit4/Tax.java || {{ cat {LOGS}/maven-red.log; exit 1; }}")
        check(f"a fix whose failing Java tests are {'all' if fix == fully else 'not all'} its own: {outcome}",
              f"{fix[:9]}  {outcome} (" in out.stdout, out.stdout + out.stderr)
    check("--help lists Gradle and Maven", all(w in subprocess.run(
        [sys.executable, "-I", str(SCORE), "--help"], capture_output=True, text=True).stdout for w in ("Gradle", "Maven Surefire")))


# go test, for real: the outcomes in one module, with a subtest and a second package, then a panic and a hang.
if shutil.which("go"):
    GO_TEST = 'package {0}\n\nimport "testing"\n\nfunc Test{1}(t *testing.T) {{ {2} }}\n'
    app = repo({"go.mod": "module example.com/app\n\ngo 1.21\n", "tax/tax.go": "package tax\n\nfunc Rate() int { return 21 }\n",
                "bill/bill.go": 'package bill\n\nimport "example.com/app/tax"\n\nfunc Tax(n int) int { return n * tax.Rate() / 100 }\n',
                "bill/bill_test.go": GO_TEST.format("bill", "Bill", "if Tax(0) != 0 { t.Fatal() }")})
    first = commit(app, "Lower the rate (#1)", {
        "tax/tax.go": "package tax\n\nfunc Rate() int { return 19 }\n",
        "tax/tax_test.go": GO_TEST.format("tax", "Rate", 't.Run("low rate", func(t *testing.T) { if Rate() != 19 { t.Fatal() } })')})
    second = commit(app, "Round a rate (#2)", {
        "tax/round.go": "package tax\n\nfunc Round() int { return 20 }\n",
        "tax/round_test.go": GO_TEST.format("tax", "Round", "if Round() != 20 { t.Fatal() }")})

    @section(app)
    def go_corpus(app):
        fixes = TMP / "go.txt"
        fixes.write_text(f"{first}\n{second}\n")
        out = score(app, "corpus", str(fixes), "--ref", "main", "--test", "go test ./...",
                    "--out", str(TMP / "go-out"))
        check("go test: a failing subtest is its test, in its package's file",
              f"{first[:9]}  caught only by its own tests" in out.stdout and
              json.loads((TMP / "go-out" / "results.json").read_text())[0]["failing"]
              == [{"test": "example.com/app/tax TestRate", "files": ["tax/tax_test.go"]}], out.stdout + out.stderr)
        check("go test: a package that no longer compiles", f"{second[:9]}  does not build" in out.stdout,
              out.stdout + out.stderr)

    api = repo({"backend/go.mod": "module example.com/api\n\ngo 1.21\n",
                "backend/tax/tax.go": "package tax\n\nfunc Rate() int { return 21 }\n"})
    commit(api, "Lower the rate (#1)", {
        "backend/tax/tax.go": "package tax\n\nfunc Rate() int { return 19 }\n",
        "backend/tax/tax_test.go": GO_TEST.format("tax", "Rate", "if Rate() != 19 { t.Fatal() }")})

    @section(api)
    def go_module_below_the_root(api):
        fixes = TMP / "go-api.txt"
        fixes.write_text("main\n")
        out = score(api, "corpus", str(fixes), "--ref", "main", "--test", "cd backend && go test ./...")
        check("go test: a fix in a module below the root is caught only by its own tests",
              "  caught only by its own tests (" in out.stdout, out.stdout + out.stderr)

    for what, clock, call, failing in (
        ("a panic outside a test names its package", 'panic("no clock")', "go Clock(); time.Sleep(time.Second)",
         "example.com/app/bill"),
        ("a test that hangs past go's own timeout is named", "select {}", "Clock()",
         "example.com/app/bill TestClock  [bill/clock_test.go]"),
    ):
        @section(app)
        def go_clock(app, what=what, clock=clock, call=call, failing=failing):
            sh(app, "git", "checkout", "-q", "-B", "base", "main")
            commit(app, "Add a clock", {"bill/clock.go": f"package bill\n\nfunc Clock() {{ {clock} }}\n"})
            sh(app, "git", "checkout", "-q", "-B", "work")
            commit(app, "Start the clock (#3)", {
                "bill/clock.go": "package bill\n\nfunc Clock() {}\n",
                "bill/clock_test.go": 'package bill\n\nimport (\n\t"testing"\n\t"time"\n)\n\n'
                                      f"func TestClock(t *testing.T) {{ {call}; _ = time.Second }}\n"})
            out = score(app, "branch", "base", "--test", "go test -timeout 5s ./...")
            check(f"go test: {what}", out.returncode == 0 and f"    {failing}\n" in out.stdout, out.stdout + out.stderr)

    # Its cache answers the second run, so 20 runs would be one (#280).
    @section(app)
    def go_steady(app):
        sh(app, "git", "checkout", "-q", "-b", "work")
        commit(app, "Add a clock", {"bill/clock.go": "package bill\n"})
        out = score(app, "steady", "main", "--runs", "3", "--test", "go test ./tax")
        check("go test: a run answered from the cache is no run", out.returncode == 2
              and "did not run example.com/app/tax again" in last(out), out.stdout + out.stderr)
        out = score(app, "steady", "main", "--runs", "3", "--test", "go test -count=1 ./tax")
        check("go test: -count=1 runs the tests each time",
              (out.returncode, last(out)) == (0, "steady: 3 of 3 runs green"), out.stdout + out.stderr)
else:
    print("SKIP go test: no go on PATH")

with ThreadPoolExecutor(4) as pool:
    longest_first = reversed(sections)
    for queued in longest_first:
        pool.submit(run_section, *queued)
shutil.rmtree(TMP, ignore_errors=True)
print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
