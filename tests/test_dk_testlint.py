#!/usr/bin/env python3
"""Runs dk-testlint on throwaway git repos: each rule on the lines a change adds and on the same lines at the base,
what it leaves alone, the repo's own boundaries, and its exit codes. Every fixture line is written for this test."""
import atexit
import importlib.machinery
import importlib.util
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
CMD = ROOT / "plugins" / "dk-guard" / "bin" / "dk-testlint"
TIER = ROOT / "plugins" / "dk" / "skills" / "code-review" / "tier"
tempfile.tempdir = tempfile.mkdtemp(prefix="dk-testlint-test-")
atexit.register(shutil.rmtree, tempfile.tempdir, ignore_errors=True)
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


def write(d, files):
    for path, text in files.items():
        p = d / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def commit(d):
    sh(d, "git", "add", "-A")
    sh(d, "git", "commit", "-qm", "change")


def repo(files=None):
    """A repo whose `base` branch holds `files` ({path: text}), with HEAD on a branch from it."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dk-testlint-"))
    sh(d, "git", "init", "-q", "-b", "base")
    sh(d, "git", "config", "user.email", "t@example.com")
    sh(d, "git", "config", "user.name", "t")
    write(d, {"README.md": "fixture\n", **(files or {})})
    commit(d)
    sh(d, "git", "checkout", "-q", "-b", "work")
    return d


def lint(d, *args, cwd=None):
    out = subprocess.run([sys.executable, "-I", str(CMD), *args], cwd=cwd or d, capture_output=True, text=True)
    return out.returncode, out.stdout.splitlines(), out.stderr.strip()


def found(d, *args):
    """The exit code, and each finding's `<path>:<line>: <rule>`."""
    code, lines, err = lint(d, *(args or ("base",)))
    return (code, [": ".join(line.split(": ")[:2]) for line in lines]) if code != 2 else (code, err)


def expect(name, d, want, *args):
    got = found(d, *args)
    check(name, got == (1 if want else 0, want), got)


def rule_case(name, files, want):
    """`files` added by the change give `want`; the same files at the base give nothing, however the change edits them."""
    d = repo()
    write(d, files)
    commit(d)
    expect(f"{name}: added", d, want)
    d = repo(files)
    write(d, {path: "\n" + text + "\n" for path, text in files.items()})
    commit(d)
    expect(f"{name}: already on the base", d, [])


GO = """\
package shelf

import (
	"testing"

	"github.com/DATA-DOG/go-sqlmock"
)

func TestListBooks(t *testing.T) {
	db, mock, _ := sqlmock.New()
	mock.ExpectQuery("SELECT title FROM books").WillReturnRows(rows)
	_ = NewShelf(db).List()
}
"""
PAGE = """\
import { vi } from 'vitest'

vi.mock('@/lib/hooks/use-things', () => ({ useThings: () => [] }))
vi.mock('./thing-picker', () => ({ ThingPicker: () => null }))
"""
# One case per rule: the file the change adds, and the lines it reports there.
CASES = {
    "own-module-mock": ("src/things/page.test.tsx", PAGE, (3, 4)),
    "sqlmock": ("internal/shelf/shelf_test.go", GO, (10, 11)),
}
for rule, (path, text, at) in CASES.items():
    rule_case(rule, {path: text}, [f"{path}:{line}: {rule}" for line in at])
d = repo({"internal/shelf/shelf_test.go": GO})
write(d, {"internal/shelf/shelf_test.go": GO.replace("\t_ =", '\tmock.ExpectExec("DELETE FROM books")\n\t_ =')})
commit(d)
expect("an expectation added to a Go test that has sqlmock already", d, ["internal/shelf/shelf_test.go:12: sqlmock"])

# The repo's own boundaries: a specifier or a test path one of the section's globs matches is not reported.
DOC = "docs/agents/workflow.md"
BOUNDARIES = """\
# Workflow

## Mock boundaries

- Print shop client: `@/lib/print-shop*`
- Catalogue import: `*/importer/*`

## Evidence

- `./thing-picker`
"""
OUTSIDE = {"web/order.test.ts": "vi.mock('@/lib/Print-Shop/client')\nvi.mock('./thing-picker')\n",
           "internal/importer/run_test.go": GO}
d = repo({DOC: BOUNDARIES})
write(d, OUTSIDE)
commit(d)
expect("only the mock no boundary matches is reported", d, ["web/order.test.ts:2: own-module-mock"])
code, lines, err = lint(d, "base")
check("the finding says to mock at a system boundary and quotes the section's bullets",
      len(lines) == 1 and "mock at a system boundary" in lines[0] and "Print shop client: `@/lib/print-shop*`" in lines[0]
      and "Catalogue import: `*/importer/*`" in lines[0] and "Evidence" not in lines[0], lines)
for what, doc in (("no section", "# Workflow\n\n## Evidence\n\n- `*`\n"),
                  ("a section that names no glob", "# Workflow\n\n## Mock boundaries\n\nNone.\n")):
    d = repo({DOC: doc})
    write(d, OUTSIDE)
    commit(d)
    code, lines, err = lint(d, "base")
    check(f"{what}: both rules with no exemption, and no boundaries quoted",
          len(lines) == 4 and not any("boundaries" in line for line in lines), lines)

MOCK = "vi.mock('./receipt')\n"
for what, files in (
    ("a mock of a package", {"web/a.test.ts": "vi.mock('sonner')\nvi.mock('@acme/ui')\njest.mock('node:fs')\n"}),
    ("the same text outside a test file", {"web/receipt-stub.ts": MOCK, "internal/fake.go": GO, "web/latest.ts": MOCK}),
    ("a test file in another language", {"tests/test_lint.py": f"SAMPLE = {MOCK!r}\n{MOCK}", "tests/notes.md": GO + MOCK}),
    ("vi.mocked", {"web/a.test.ts": "vi.mocked('./receipt')\n"}),
    ("a comment", {"web/a.test.ts": f"// {MOCK}/*\n * {MOCK} */\nrun() // {MOCK}",
                   "internal/a_test.go": "package a\n\n// sqlmock is gone\n/* sqlmock */\n"}),
    # A repo that lints its tests itself keeps such calls as its rule's sample code.
    ("a mock inside a string", {"lint/rule.test.ts": f"""\
const samples = [{{ code: "{MOCK.strip()}\\nvi.mock('./till')" }}, `
  jest.mock('./receipt')`]
"""}),
):
    d = repo()
    write(d, files)
    commit(d)
    expect(f"left alone: {what}", d, [])
d = repo({"web/a.test.ts": MOCK + "run()\n", "web/b.test.ts": MOCK})
write(d, {"web/a.test.ts": "run()\n"})
(d / "web/b.test.ts").unlink()
commit(d)
expect("left alone: a removed line and a deleted file", d, [])
OLD = MOCK + "".join(f"step({i})\n" for i in range(20))
d = repo({"web/a.test.ts": OLD})
sh(d, "git", "mv", "web/a.test.ts", "web/b.test.ts")
write(d, {"web/b.test.ts": OLD + "vi.mock('../till')\n"})
commit(d)
expect("a moved file: only the line it gained", d, ["web/b.test.ts:22: own-module-mock"])

# Every shape of a test file's name, and of the call.
SHAPES = ["web/a.spec.js", "web/__tests__/a.jsx", "e2e/a.mts", "tests/web/setup.ts", "web/test_a.cjs", "web/a_test.tsx",
          "web/testdata/a.ts"]
d = repo()
write(d, {path: MOCK for path in SHAPES})
commit(d)
expect("a test file by its name or its directory", d, sorted(f"{path}:1: own-module-mock" for path in SHAPES))
CALLS = {
    "jest.mock": "jest.mock('../receipt')\n",
    "a ~/ specifier": 'vi.mock("~/receipt")\n',
    "a call that breaks after the bracket": "vi.mock(\n  './receipt',\n)\n",
    "a comment before the bracket": "jest.mock /* ours */ ('./receipt')\n",
    "a call broken over lines": "vi\n  .mock\n  ('./receipt')\n",
    "a type argument": "vi.mock<typeof import('./receipt')>('./receipt', fake)\n",
    "an import() argument": "vi.mock(import('./receipt'), fake)\n",
    "a line under a URL and a quoted glob": "open('https://x.test/*')\nvi.mock('./receipt') // see './b'\n",
}
for what, text in CALLS.items():
    d = repo()
    write(d, {"web/a.test.ts": text})
    commit(d)
    expect(f"{what}", d, [f"web/a.test.ts:{2 if 'URL' in what else 1}: own-module-mock"])
RAW = GO.replace("\tdb, mock", "\tparts := strings.Split(path, `\\`)\n\tdb, mock").replace('"SELECT title FROM books"',
                                                                                         "`SELECT title FROM books`")
d = repo()
write(d, {"internal/shelf/shelf_test.go": RAW})
commit(d)
expect("a Go raw string that ends in a backslash", d, [f"internal/shelf/shelf_test.go:{n}: sqlmock" for n in (11, 12)])
d = repo({"web/a.test.ts": "vi.mock(\n  'sonner',\n)\n"})
write(d, {"web/a.test.ts": "vi.mock(\n  './receipt',\n)\n"})
commit(d)
expect("a base call whose specifier line the change rewrites", d, ["web/a.test.ts:2: own-module-mock"])

# Uncommitted work is part of the change, wherever in the repo the command starts.
d = repo({"web/unstaged.test.ts": "run()\n"})
write(d, {"web/staged.test.ts": MOCK})
sh(d, "git", "add", "-A")
write(d, {"web/unstaged.test.ts": "run()\n" + MOCK, "web/ünew file.test.ts": MOCK})
want = ["web/staged.test.ts:1: own-module-mock", "web/unstaged.test.ts:2: own-module-mock",
        "web/ünew file.test.ts:1: own-module-mock"]
expect("staged, unstaged and untracked lines", d, want)
(d / "docs").mkdir()
code, lines, err = lint(d, "base", cwd=d / "docs")
check("run from a subdirectory: the same findings", code == 1 and len(lines) == 3, (code, lines, err))

d = repo({"web/[ab]/x.test.ts": MOCK + "run()\n", "web/a/x.test.ts": "run()\n"})
write(d, {"web/[ab]/x.test.ts": MOCK + "walk()\n", "web/a/x.test.ts": "walk()\n"})
commit(d)
expect("a path that reads as a glob of another", d, [])

# The base: the argument, or origin/pre-main when origin has it, else origin/main, as `tier` reads it.
d = repo()
write(d, {"web/a.test.ts": MOCK})
commit(d)
bare = pathlib.Path(tempfile.mkdtemp(prefix="dk-testlint-origin-")) / "origin.git"
sh(d, "git", "init", "-q", "--bare", str(bare))
sh(d, "git", "remote", "add", "origin", str(bare))
sh(d, "git", "push", "-q", "origin", "base:refs/heads/main", "work:refs/heads/pre-main")
sh(d, "git", "fetch", "-q", "origin")
check("no argument: origin/pre-main", lint(d)[0] == 0, lint(d))
url = sh(d, "git", "remote", "get-url", "origin").strip()
sh(d, "git", "remote", "set-url", "origin", "/no/such/origin.git")
check("no argument and an origin that does not answer: the fetched origin/pre-main", lint(d)[0] == 0, lint(d))
sh(d, "git", "remote", "set-url", "origin", url)
sh(d, "git", "push", "-q", "origin", "--delete", "pre-main")
check("no argument and no pre-main on origin: origin/main", lint(d)[0] == 1, lint(d))

# What it cannot read is exit 2, never a pass or a finding.
code, lines, err = lint(d, "no-such-ref")
check("a base that does not resolve: exit 2 with the ref named",
      code == 2 and not lines and "no-such-ref does not resolve" in err, (code, lines, err))
code, lines, err = lint(pathlib.Path(tempfile.mkdtemp(prefix="dk-testlint-none-")), "base")
check("outside a repo: exit 2", code == 2 and not lines and "not a git repository" in err, (code, lines, err))
sh(d, "git", "checkout", "-q", "--orphan", "unrelated")
commit(d)
code, lines, err = lint(d, "base")
check("a base with no common history: exit 2", code == 2 and not lines and "merge-base" in err, (code, lines, err))
for args in (["--strict"], ["base", "work"]):
    code, lines, err = lint(d, *args)
    check(f"{' '.join(args)}: exit 2 with the usage", code == 2 and "dk-testlint [<base>]" in err, (code, lines, err))

# --help documents each rule, the section, and the line that finds the command under the push hook.
code, lines, err = lint(d, "--help")
text = "\n".join(lines)
rules = re.findall(r"^  ([a-z-]+)  +\S", text, re.M)
check("--help names the section and the exit codes", code == 0 and "`## Mock boundaries`" in text
      and "docs/agents/workflow.md" in text and "Exit 0" in text, (code, text, err))
check("--help names the JavaScript mocks it does not read", "regex literal" in text and "backtick" in text and "`/*`" in text, text)
check("each rule --help lists has its case here", sorted(rules) == sorted(CASES), (rules, sorted(CASES)))
snippet = re.search(r"^ +(testlint=.*)$", text, re.M)
check("--help gives a gate the line that finds the command", snippet is not None, text)
if snippet:
    d = repo()
    write(d, {"web/a.test.ts": MOCK})
    out = subprocess.run(["/bin/bash", "-c", snippet.group(1) + '\n"$testlint" base'], cwd=d, capture_output=True,
                         text=True, env={"PATH": os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep)
                                                                if not (pathlib.Path(p) / "dk-testlint").exists()),
                                         "HOME": os.environ["HOME"], "CLAUDE_PLUGIN_ROOT": str(CMD.parent.parent)})
    check("that line runs it with the plugin's root alone, as under the push hook",
          out.returncode == 1 and "own-module-mock" in out.stdout, (out.returncode, out.stdout, out.stderr))
    check("the README gives a gate the same line", f"`{snippet.group(1)}`".replace("|", r"\|") in (ROOT / "README.md").read_text())  # in a table cell

# dk-guard and dk install apart, so dk-testlint carries its own copy of `tier`'s test-file definition.
def load(path):
    loader = importlib.machinery.SourceFileLoader(path.name.replace("-", "_"), str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


command, tier = load(CMD), load(TIER)
mine, tiers = command.is_test_file, tier.is_test_file
TESTS = [*SHAPES, "shelf_test.go", "test_shelf", "a/shelf_test", "a/list.test.tsx", "tests/fixtures/book.json",
         "a/testdata/book.json", "web/list.snap",
         "src/test/java/shop/Fakes.java", "core/src/test/resources/book.json", "it/ShelfTest.java", "it/ShelfTests.java",
         "it/ShelfIT.java", "it/ShelfTest.kt", "it/ShelfTest.scala"]
OTHERS = ["web/latest.ts", "web/contest.ts", "web/test.ts", "web/a.test.snap.ts", "web/a.tests.ts", "test/a.ts",
          "web/mytests/a.ts", "Tests/a.ts", "web/e2e.ts", "internal/shelf_test.gen.go", "web/spec.ts", "tests", "testdata",
          "src/main/java/shop/Contest.java", "src/main/java/shop/Audit.java", "test/java/shop/Shelf.java",
          "mysrc/test/Shelf.java", "src/testing/Shelf.java", "web/ShelfTest.ts"]
apart = [path for path in TESTS + OTHERS if mine(path) != tiers(path)]
check("the test files are those `tier` counts", not apart, apart)
check("and the paths compared hold both kinds", all(map(mine, TESTS)) and not any(map(mine, OTHERS)),
      [p for p in TESTS if not mine(p)] + [p for p in OTHERS if mine(p)])
# And its own reading of a workflow.md section.
d = repo({"docs/agents/workflow.md": "## Mock boundaries  \n\nWhat `these.ts` are:\n\n* `@/a/*`, `b/*.go`\n  - nested: `c?.ts`\n"
                                     "`d.ts`\n### Sub\n- `e.ts`\n- none\n\n## Next\n\n- `f.ts`\n"})
got, want = command.boundaries(d)[1], tier.section_globs(d, "Mock boundaries")
check("the boundaries are the globs `tier` reads in a section", got == want and len(want) == 4, (got, want))

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
