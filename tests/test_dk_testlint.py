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

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
