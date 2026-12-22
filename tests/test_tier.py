#!/usr/bin/env python3
"""Runs dk:code-review's tier script against fixture repos: each threshold, a risk path overriding size, a repo
with no risk-path list, deletions and untracked files counted, the split into test and code lines that follows it,
the old-rows flag that ends it, dk-guard's copies of its reading, and the default list dk:setup's template carries."""
import importlib.machinery
import importlib.util
import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
TIER = ROOT / "plugins" / "dk" / "skills" / "code-review" / "tier"
GUARD = ROOT / "plugins" / "dk-guard" / "scripts" / "guard-bash.py"
TEMPLATE = ROOT / "plugins" / "dk" / "skills" / "setup" / "workflow-parameters.md"

LIST = "# Workflow\n\n## Risk paths\n\n- Migrations: `*migrations/*`\n- Mail: `*mail*`, `*sms*`\n\n## Evidence\n\n- `*.go`\n"
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def sh(cwd, *args):
    out = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"FAIL setup: {' '.join(args)}: {out.stderr}")
    return out.stdout


def repo(workflow=LIST, files=None):
    """A repo whose `base` branch holds the workflow doc and `files` ({path: line count}), with HEAD on a branch
    from it."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dk-tier-"))
    sh(d, "git", "init", "-q", "-b", "base")
    sh(d, "git", "config", "user.email", "t@example.com")
    sh(d, "git", "config", "user.name", "t")
    if workflow is not None:
        (d / "docs/agents").mkdir(parents=True)
        (d / "docs/agents/workflow.md").write_text(workflow)
    for path, n in (files or {"src/app.py": 1}).items():
        write(d, path, n)
    sh(d, "git", "add", "-A")
    sh(d, "git", "commit", "-qm", "base")
    sh(d, "git", "checkout", "-q", "-b", "work")
    return d


def write(d, path, n, start=0):
    p = d / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(f"line {i}\n" for i in range(start, start + n)))


def commit(d):
    sh(d, "git", "add", "-A")
    sh(d, "git", "commit", "-qm", "change")


def tier(d, *args, cwd=None):
    out = subprocess.run([sys.executable, "-I", str(TIER), *args], cwd=cwd or d, capture_output=True, text=True)
    return out.returncode, out.stdout.strip(), out.stderr.strip()


def first_word(d, *args):
    code, out, err = tier(d, *args)
    return (out.split(":")[0] if code == 0 else f"exit {code}: {err}"), out


def expect(name, d, want, *args):
    got, out = first_word(d, *(args or ("base",)))
    check(name, got == want, f"want {want}, got {out!r}")


# Size thresholds, in a repo with a risk-path list and no risk path touched.
d = repo()
write(d, "src/new.py", 60)
commit(d)
expect("60 changed lines in 1 file: small", d, "small")

d = repo()
write(d, "src/a.py", 20)
write(d, "src/b.py", 20)
write(d, "src/c.py", 20)
commit(d)
expect("60 changed lines in 3 files: small", d, "small")

d = repo()
write(d, "src/new.py", 61)
commit(d)
expect("61 changed lines: standard", d, "standard")

d = repo()
for name in "abcd":
    write(d, f"src/{name}.py", 1)
commit(d)
expect("4 files: standard", d, "standard")

d = repo()
write(d, "src/new.py", 500)
commit(d)
expect("500 changed lines: standard", d, "standard")

d = repo()
write(d, "src/new.py", 501)
commit(d)
expect("501 changed lines: risky", d, "risky")

# Deletions count as changed lines: 61 lines removed from a file is not a small change.
d = repo(files={"src/old.py": 61})
(d / "src/old.py").unlink()
commit(d)
expect("61 deleted lines: standard", d, "standard")
d = repo(files={"src/app.py": 40})
write(d, "src/app.py", 40, start=100)
commit(d)
expect("40 lines rewritten (40 added, 40 deleted): standard", d, "standard")

# A risk path overrides size, and its match is named.
d = repo()
write(d, "db/migrations/0002_add_index.sql", 1)
commit(d)
got, out = first_word(d, "base")
check("a 1-line migration: risky", got == "risky", out)
check("the risky line names the path and the glob", "db/migrations/0002_add_index.sql" in out
      and "*migrations/*" in out, out)
d = repo(files={"app/Mailer.py": 3})
(d / "app/Mailer.py").unlink()
commit(d)
expect("deleting a file on a risk path, matched without regard to case: risky", d, "risky")
d = repo()
write(d, "main.go", 1)
commit(d)
expect("a glob outside the ## Risk paths section is not a risk path", d, "small")

# Without a list, never small.
d = repo(workflow=None)
write(d, "src/new.py", 1)
commit(d)
got, out = first_word(d, "base")
check("no workflow.md: standard", got == "standard", out)
check("the standard line names the missing list", "risk-path list" in out, out)
d = repo(workflow="# Workflow\n\n## Evidence\n\n- none\n")
write(d, "src/new.py", 1)
commit(d)
expect("a workflow.md without ## Risk paths: standard", d, "standard")
d = repo(workflow="# Workflow\n\n## Risk paths\n\nNone yet.\n")
write(d, "src/new.py", 1)
commit(d)
expect("a ## Risk paths section with no glob: standard", d, "standard")
d = repo(workflow=None)
write(d, "src/new.py", 501)
commit(d)
expect("no list and over 500 lines: risky", d, "risky")

# Uncommitted and untracked work counts, as dk:code-review reviews it.
d = repo()
write(d, "src/app.py", 30, start=10)
write(d, "src/untracked.py", 30)
expect("31 unstaged and 30 untracked lines: standard", d, "standard")
d = repo()
write(d, "notes/mail-draft.txt", 1)
expect("an untracked file on a risk path: risky", d, "risky")
d = repo()
write(d, "other/mailout.txt", 70)
code, out, err = tier(d, "base", cwd=d / "src")
check("run from a subdirectory, an untracked file outside it on a risk path: risky", out.startswith("risky")
      and "other/mailout.txt" in out, out + err)

# The base: the argument, or origin/pre-main when origin has it, else origin/main.
d = repo()
write(d, "src/new.py", 61)
commit(d)
bare = pathlib.Path(tempfile.mkdtemp(prefix="dk-tier-origin-")) / "origin.git"
sh(d, "git", "init", "-q", "--bare", str(bare))
sh(d, "git", "remote", "add", "origin", str(bare))
sh(d, "git", "push", "-q", "origin", "base:refs/heads/main", "base:refs/heads/pre-main")
sh(d, "git", "fetch", "-q", "origin")
got, out = first_word(d)
check("no argument: standard against origin/pre-main", got == "standard", out)
sh(d, "git", "push", "-q", "origin", "work:refs/heads/pre-main")
sh(d, "git", "fetch", "-q", "origin")
code, out, err = tier(d)
check("no argument, branch level with origin/pre-main: nothing changed, so small", out.startswith("small"), out + err)
url = sh(d, "git", "remote", "get-url", "origin").strip()
sh(d, "git", "remote", "set-url", "origin", "/no/such/origin.git")
code, out, err = tier(d)
check("no argument, an origin that does not answer: measured from the fetched origin/pre-main", out.startswith("small"),
      out + err)
sh(d, "git", "remote", "set-url", "origin", url)
sh(d, "git", "push", "-q", "origin", "--delete", "pre-main")
sh(d, "git", "fetch", "-q", "--prune", "origin")
got, out = first_word(d)
check("no argument, origin has no pre-main: measured from origin/main", got == "standard", out)
code, out, err = tier(d, "no-such-ref")
check("a base that does not resolve: exit 2 with the ref named", code == 2 and "no-such-ref" in err, (code, out, err))

# The split into test and code lines follows the tier and its reason (#249).
d = repo()
write(d, "src/app.py", 4)
write(d, "tests/test_app.py", 9)
commit(d)
code, out, err = tier(d, "base")
check("one new test file and one code file: the split names both",
      out == "small: 12 changed lines in 2 files, no risk path; tests +9 in 1 new files, code +3", out + err)
d = repo()
write(d, "src/app.py", 4)
commit(d)
code, out, err = tier(d, "base")
check("no test changed: the split says so",
      out == "small: 3 changed lines in 1 files, no risk path; tests +0 in 0 new files, code +3", out + err)
d = repo(files={"src/app.py": 1, "tests/test_app.py": 5, "tests/test_old.py": 6})
write(d, "tests/test_app.py", 5, start=3)
(d / "tests/test_old.py").unlink()
write(d, "tests/test_untracked.py", 2)
code, out, err = tier(d, "base")
check("a changed test file is not new, an untracked one is, and deleted test lines are no added ones",
      out == "small: 14 changed lines in 3 files, no risk path; tests +5 in 1 new files, code +0", out + err)
for name, files, workflow, want in (
    ("a risk path", {"db/migrations/2.sql": 1, "a_test.go": 2}, LIST,
     "risky: db/migrations/2.sql matches risk path `*migrations/*` (3 changed lines in 2 files); "
     "tests +2 in 1 new files, code +1"),
    ("over 500 lines", {"src/new.py": 501}, LIST,
     "risky: 501 changed lines in 1 files, over 500; tests +0 in 0 new files, code +501"),
    ("no risk-path list", {"src/new.py": 1}, None,
     "standard: 1 changed lines in 1 files; no risk-path list in docs/agents/workflow.md, so never small; "
     "tests +0 in 0 new files, code +1"),
):
    d = repo(workflow=workflow)
    for path, n in files.items():
        write(d, path, n)
    commit(d)
    code, out, err = tier(d, "base")
    check(f"{name}: the split follows the text that was there", out == want, out + err)
# The split informs and never judges: the same size gives the same tier and text whether its lines are tests or code.
for n, want in ((60, "small: 60 changed lines in 1 files, no risk path"),
                (61, "standard: 61 changed lines in 1 files, no risk path"),
                (500, "standard: 500 changed lines in 1 files, no risk path"),
                (501, "risky: 501 changed lines in 1 files, over 500")):
    for path, split in (("src/new.py", f"tests +0 in 0 new files, code +{n}"),
                        ("tests/new.py", f"tests +{n} in 1 new files, code +0")):
        d = repo()
        write(d, path, n)
        commit(d)
        code, out, err = tier(d, "base")
        check(f"{n} lines in {path}: the tier comes from all changed lines", out == f"{want}; {split}", out + err)

# A stored-row path makes the change risky at any size and ends the line with the flag, after the split (#251).
ROWS = "\n## Stored-row paths\n\n- Migrations: `*migrations/*`\n- Lists: `*Query/Guests*`, `store/guests.go`\n"
SPLIT = "; tests +0 in 0 new files, code +1"
for name, path, workflow, want in (
    ("a stored-row path that is no risk path", "store/guests.go", LIST + ROWS,
     f"risky: store/guests.go matches stored-row path `store/guests.go` (1 changed lines in 1 files){SPLIT}"
     "; old rows: store/guests.go"),
    ("a stored-row path, matched without regard to case, in a repo with no risk-path list", "api/query/guests_list.go",
     "# Workflow\n" + ROWS,
     f"risky: api/query/guests_list.go matches stored-row path `*Query/Guests*` (1 changed lines in 1 files){SPLIT}"
     "; old rows: api/query/guests_list.go"),
    ("a path that is on both lists", "db/migrations/2.sql", LIST + ROWS,
     f"risky: db/migrations/2.sql matches risk path `*migrations/*` (1 changed lines in 1 files){SPLIT}"
     "; old rows: db/migrations/2.sql"),
    ("a list, and a change off it", "src/new.py", LIST + ROWS,
     f"small: 1 changed lines in 1 files, no risk path{SPLIT}"),
    ("no ## Stored-row paths section", "store/guests.go", LIST,
     f"small: 1 changed lines in 1 files, no risk path{SPLIT}"),
    ("a ## Stored-row paths section with no glob", "store/guests.go", LIST + "\n## Stored-row paths\n\nNone yet.\n",
     f"small: 1 changed lines in 1 files, no risk path{SPLIT}"),
):
    d = repo(workflow=workflow)
    write(d, path, 1)
    commit(d)
    code, out, err = tier(d, "base")
    check(f"old rows, {name}", out == want, out + err)
d = repo(workflow=LIST + ROWS)
for path in ("store/guests.go", "api/query/guests_list.go"):
    write(d, path, 1)
code, out, err = tier(d, "base")
check("two stored-row paths, untracked: the flag names the first", out.endswith("; old rows: api/query/guests_list.go"),
      out + err)

# What counts as a test file: on the line, in --help, and for a script that imports the definition.
TESTS = ("store/bookings_test.go", "test_ledger.py", "app/test_ledger.py", "web/list.test.tsx", "web/list.spec.ts",
         "tests/helpers/seed.sql", "api/tests/seed.go", "web/__tests__/list.tsx", "e2e/booking.ts", "web/e2e/book.ts",
         "testdata/a.json", "src/testdata/deep/a.golden", "web/list.snap", "web/list.test.tsx.snap")
CODE = ("src/contest.py", "src/latest_tests.go", "web/test.ts", "web/spec.ts", "web/list.tests.ts", "src/testdata.json",
        "src/mytestdata/a.json", "web/snap.ts", "web/list.snap.ts", "test/seed.go", "src/attest_ledger.py", "docs/e2e.md",
        "src/bookings_testing.go")
d = repo()
for path in TESTS + CODE:
    write(d, path, 1)
commit(d)
code, out, err = tier(d, "base")
check("each test name and directory counts, and none that only looks like one",
      out.endswith(f"; tests +{len(TESTS)} in {len(TESTS)} new files, code +{len(CODE)}"), out + err)
code, out, err = tier(d, "--help")
for word in ("`_test`", "`test_`", "`.test.`", "`.spec.`", "`tests`", "`__tests__`", "`e2e`", "`testdata`", "`.snap`",
             "SourceFileLoader"):
    check(f"--help documents the test-file definition: {word}", word in out + err, out + err)
loader = importlib.machinery.SourceFileLoader("tier", str(TIER))
imported = importlib.util.module_from_spec(importlib.util.spec_from_loader("tier", loader))
loader.exec_module(imported)
wrong = [p for p in TESTS if not imported.is_test_file(p)] + [p for p in CODE if imported.is_test_file(p)]
check("another script imports the same definition", not wrong, wrong)

# The Maven and Gradle layout, and the test names of the JVM languages (#277).
JAVA_TESTS = ("src/test/java/shop/FooTest.java", "core/src/test/java/shop/Fakes.java", "src/test/resources/orders.json",
              "it/shop/FooTest.java", "it/shop/FooTests.java", "it/shop/FooIT.java", "app/FooTest.kt", "app/FooSuiteTests.scala")
JAVA_CODE = ("src/main/java/shop/Foo.java", "src/main/java/shop/Contest.java", "src/main/java/shop/Audit.java",
             "src/main/java/shop/TestClock.java", "src/main/java/test/Foo.java", "test/java/shop/Foo.java",
             "mysrc/test/Foo.java", "src/testing/Foo.java", "web/FooTest.ts", "src/main/resources/FooTest.xml")
d = repo()
write(d, "src/main/java/shop/Foo.java", 2)
write(d, "src/test/java/shop/FooTest.java", 3)
commit(d)
code, out, err = tier(d, "base")
check("a Maven change: src/test/ is tests, src/main/ is code", out.endswith("; tests +3 in 1 new files, code +2"), out + err)
wrong = ([p for p in JAVA_TESTS if not imported.is_test_file(p)] + [p for p in JAVA_CODE if imported.is_test_file(p)])
check("each JVM test name counts, and none that only looks like one", not wrong, wrong)
code, out, err = tier(d, "--help")
for word in ("`src/test/`", "`Test`", "`Tests`", "`IT`"):
    check(f"--help documents the test-file definition: {word}", word in out + err, out + err)

# dk-guard installs without dk, so it holds copies of the section's reading and of the default base: each gives what
# tier gives (#251).
guard_spec = importlib.util.spec_from_file_location("guard_bash", GUARD)
guard = importlib.util.module_from_spec(guard_spec)
guard_spec.loader.exec_module(guard)
for name, workflow in (
    ("a list", LIST + ROWS),
    ("a list mid-file, with starred, indented and prose lines",
     "## Stored-row paths  \n\nWhat `these.go` are:\n\n* `a/*`, `B/*.sql`\n  - nested: `c?.go`\n`d.go`\n### Sub\n- `e.go`\n\n"
     "## Next\n\n- `f.go`\n"),
    ("no glob", "## Stored-row paths\n\n- none\n"),
    ("a deeper heading", "### Stored-row paths\n\n- `a.go`\n"),
    ("no section", LIST),
    ("no workflow.md", None),
):
    d = repo(workflow=workflow)
    want = imported.section_globs(d, "Stored-row paths") or []
    check(f"the guard reads the same stored-row globs as tier: {name}", guard.stored_row_globs(str(d)) == want,
          (guard.stored_row_globs(str(d)), want))
for name, heads in (("a pre-main on origin", ["main", "pre-main"]), ("no pre-main on origin", ["main"])):
    d = repo(workflow=LIST + ROWS)
    bare = pathlib.Path(tempfile.mkdtemp(prefix="dk-tier-origin-")) / "origin.git"
    sh(d, "git", "init", "-q", "--bare", str(bare))
    sh(d, "git", "remote", "add", "origin", str(bare))
    write(d, "store/guests.go", 1)
    commit(d)
    sh(d, "git", "push", "-q", "origin", "base:refs/heads/main", *([] if len(heads) == 1 else ["work:refs/heads/pre-main"]))
    sh(d, "git", "fetch", "-q", "origin")
    write(d, "db/migrations/2.sql", 1)
    code, out, err = tier(d)
    flag = out.partition("; old rows: ")[2]
    check(f"with {name}, the guard finds the path tier flags", flag and guard.touched_stored_row(str(d), None) == flag,
          (out, err, guard.touched_stored_row(str(d), None)))
    os.chdir(d)  # default_base reads the current directory, as tier does
    bases = imported.default_base(), "origin/" + guard.tier_base(str(d))
    check(f"with {name}, the guard takes tier's default base", bases == (f"origin/{heads[-1]}",) * 2, bases)
    os.chdir(ROOT)

# dk:setup's template list is one the script reads, and it covers the default risk areas.
section = re.search(r"^## Risk paths\n.*?(?=^## |\Z)", TEMPLATE.read_text(), re.M | re.S)
check("setup's workflow-parameters.md carries a ## Risk paths template", section is not None)
if section:
    for path in ("db/migrations/0003_users.sql", "prisma/schema.prisma", "internal/auth/session.go",
                 "src/billing/invoice.ts", "src/payments/stripe.ts", "api/routes/users.ts", "openapi.yaml",
                 "src/mail/send.ts", "src/sms/twilio.ts", "src/push/fcm.ts", ".github/workflows/ci.yml",
                 "Dockerfile", "api/Dockerfile.prod", "package-lock.json", "pnpm-lock.yaml", "go.sum", "tools/lint/go.sum",
                 "uv.lock"):
        d = repo(workflow="# Workflow\n\n" + section.group(0))
        write(d, path, 1)
        commit(d)
        expect(f"setup's default list: {path} is risky", d, "risky")
    d = repo(workflow="# Workflow\n\n" + section.group(0))
    write(d, "src/components/Button.tsx", 5)
    commit(d)
    expect("setup's default list: a small UI change is small", d, "small")

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
