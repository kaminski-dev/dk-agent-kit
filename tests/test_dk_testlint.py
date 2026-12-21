#!/usr/bin/env python3
"""Runs dk-testlint on throwaway git repos: each rule on the lines a change adds and on the same lines at the base,
what it leaves alone, the repo's own boundaries, and its exit codes. Every fixture line is written for this test."""
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
CMD = ROOT / "plugins" / "dk-guard" / "bin" / "dk-testlint"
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


def on_base_too(name, files, want):
    """`files` added by the change give `want`; the same files at the base give nothing, however the change edits them."""
    d = repo()
    write(d, files)
    commit(d)
    expect(f"{name}: added", d, want)
    d = repo(files)
    write(d, {path: "\n" + text + "\n" for path, text in files.items()})
    commit(d)
    expect(f"{name}: already on the base", d, [])


# One case per rule: the change's files, and the findings they give.
on_base_too("own-module-mock", {"src/things/page.test.tsx": """\
import { vi } from 'vitest'

vi.mock('@/lib/hooks/use-things', () => ({ useThings: () => [] }))
vi.mock('./thing-picker', () => ({ ThingPicker: () => null }))
"""}, ["src/things/page.test.tsx:3: own-module-mock", "src/things/page.test.tsx:4: own-module-mock"])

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
on_base_too("sqlmock", {"internal/shelf/shelf_test.go": GO}, [
    f"internal/shelf/shelf_test.go:{line}: sqlmock" for line in (6, 10, 11)])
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
          len(lines) == 5 and not any("boundaries" in line for line in lines), lines)

# What it leaves alone.
MOCK = "vi.mock('./receipt')\n"
for what, files in (
    ("a mock of a package", {"web/a.test.ts": "vi.mock('sonner')\nvi.mock('@acme/ui')\njest.mock('node:fs')\n"}),
    ("the same text outside a test file", {"web/receipt-stub.ts": MOCK, "internal/fake.go": GO, "web/latest.ts": MOCK}),
    ("a test file in another language", {"tests/test_lint.py": f"SAMPLE = {MOCK!r}\n{MOCK}", "tests/notes.md": GO + MOCK}),
    ("vi.mocked", {"web/a.test.ts": "vi.mocked('./receipt')\n"}),
    ("a comment", {"web/a.test.ts": f"// {MOCK}/*\n * {MOCK} */\nrun() // {MOCK}",
                   "internal/a_test.go": "package a\n\n// sqlmock is gone\n/* sqlmock */\n"}),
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
SHAPES = ["web/a.spec.js", "web/__tests__/a.jsx", "e2e/a.mts", "tests/web/setup.ts", "web/test_a.cjs", "web/a_test.tsx"]
d = repo()
write(d, {path: MOCK for path in SHAPES})
commit(d)
expect("a test file by its name or its directory", d, sorted(f"{path}:1: own-module-mock" for path in SHAPES))
CALLS = {
    "jest.mock": "jest.mock('../receipt')\n",
    "a ~/ specifier": 'vi.mock("~/receipt")\n',
    "a call that breaks after the bracket": "vi.mock(\n  './receipt',\n)\n",
    "a type argument": "vi.mock<typeof import('./receipt')>('./receipt', fake)\n",
    "an import() argument": "vi.mock(import('./receipt'), fake)\n",
    "a line under a URL and a quoted glob": "open('https://x.test/*')\nvi.mock('./receipt') // see './b'\n",
}
for what, text in CALLS.items():
    d = repo()
    write(d, {"web/a.test.ts": text})
    commit(d)
    expect(f"{what}", d, [f"web/a.test.ts:{2 if 'URL' in what else 1}: own-module-mock"])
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

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
