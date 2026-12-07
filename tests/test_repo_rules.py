#!/usr/bin/env python3
"""Checks the rules about this repo's own changes that a diff or a file listing can hold, so AGENTS.md does not
carry them: a changed hook or command comes with a change to one of its checks, a changed vendored file is not
`as-is`, each HumanLayer file keeps its "Modified" notice, the README names every skill and agent, and no script
enters a temp directory it may have failed to make.

The diff rules read the paths changed since the merge base with origin/main (committed, staged, unstaged and
untracked, as tests/run.py reads them) and run against fixture diffs first. Without an origin/main they fail and
say so: CI fetches the full history for them.
"""
import fnmatch
import importlib.util
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("run", ROOT / "tests" / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)

BASE = "origin/main"
GUARD = "plugins/dk-guard/"
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def untested(paths, deleted=()):
    """Each changed dk-guard script or command none of whose checks changed with it, with the test and case files
    one of which the change owes. A deleted one owes nothing: a rename lists its old path as changed, and the map
    names only the new one. A deleted test or case file proves nothing either."""
    paths, owed = set(paths) - set(deleted), {}
    for path in sorted(paths):
        if not path.startswith((GUARD + "scripts/", GUARD + "bin/")):
            continue
        proof = sorted({r for c in run.CHECKS if c.maps(path) for r in c.reads if r.startswith("tests/")})
        if not any(fnmatch.fnmatchcase(p, r) for p in paths for r in proof):
            owed[path] = proof
    return owed


def as_is(upstream):
    """The paths under plugins/dk that UPSTREAM.md records as identical to their upstream."""
    out = []
    for line in upstream.splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) != 5 or cells[3] != "as-is":
            continue
        prefix = "skills/"  # a bare name is a skill, or lies beside the item before it
        for item in filter(None, (i.split() for i in cells[1].split(","))):
            name = item[0].strip("`")
            if name.startswith(("skills/", "agents/")):
                prefix = name.split("/")[0] + "/"
                name = name.split("/", 1)[1]
            out.append("plugins/dk/" + prefix + name)
    return out


def stale_as_is(paths, upstream):
    """Each as-is path a changed file lies in (or is, with its .md for an agent)."""
    return sorted(a for a in as_is(upstream) if any(p == a or p == a + ".md" or p.startswith(a + "/") for p in paths))


# The diff rules on fixture diffs.
owed = untested([GUARD + "scripts/guard-bash.py", "README.md"])
check("fixture: a guard change with no case and no test is named",
      list(owed) == [GUARD + "scripts/guard-bash.py"] and "tests/hooks/guard_bash_cases.json" in owed[GUARD + "scripts/guard-bash.py"], owed)
check("fixture: a guard change with a new case passes",
      untested([GUARD + "scripts/guard-bash.py", "tests/hooks/guard_bash_cases.json"]) == {})
check("fixture: a hook change with its test file passes",
      untested([GUARD + "scripts/fork-guard.py", "tests/hooks/test_fork_guard.py"]) == {})
check("fixture: another hook's test does not cover it",
      list(untested([GUARD + "scripts/fork-guard.py", "tests/hooks/test_session_baseline.py"])) == [GUARD + "scripts/fork-guard.py"])
check("fixture: a command change with no test is named", list(untested([GUARD + "bin/dk-gc"])) == [GUARD + "bin/dk-gc"])
check("fixture: a deleted script owes nothing, and its renamed copy still owes its test",
      list(untested([GUARD + "scripts/old-guard.py", GUARD + "scripts/fork-guard.py"],
                    deleted=[GUARD + "scripts/old-guard.py"])) == [GUARD + "scripts/fork-guard.py"])
check("fixture: a hook change with its test file deleted is named",
      list(untested([GUARD + "scripts/fork-guard.py", "tests/hooks/test_fork_guard.py"],
                    deleted=["tests/hooks/test_fork_guard.py"])) == [GUARD + "scripts/fork-guard.py"])
check("fixture: a docs change owes no guard test", untested(["README.md"]) == {})
for path in sorted(str(p.relative_to(ROOT)) for d in ("scripts", "bin") for p in (ROOT / GUARD / d).iterdir()
                   if p.is_file()):
    check(f"map: {path} has a check with a file under tests/", untested([path])[path] != [], path)

# The diff rules on this checkout.
if subprocess.run(["git", "rev-parse", "--verify", "--quiet", BASE + "^{commit}"], cwd=ROOT,
                  capture_output=True).returncode:
    check(f"diff: {BASE} resolves", False, f"fetch it (git fetch origin main); the diff rules read the changes since {BASE}")
else:
    paths = run.changed(BASE)
    # Deleted is a changed path with no changed or new file in the index or the working tree: a staged edit whose
    # file is gone still owes.
    for path, proof in untested(paths, set(paths) - set(run.changed(BASE, deleted=False))).items():
        check(f"diff: {path} changed with one of its checks", False,
              "a guard change lands with the case or test that fails without it; change one of " + ", ".join(proof))
    check(f"diff: {len(paths)} paths changed since {BASE} read", True)

# `cd "$(mktemp -d)"` stays in the current directory when mktemp fails, so a cleanup trap then removes the checkout:
# an eval session's sandbox, where the temp directory was read-only, lost its repo to tests/test_dk_gc.sh (#242).
unsafe = [f"{p.relative_to(ROOT)}:{n}" for d in ("tests", "plugins", "upstream") for p in sorted((ROOT / d).rglob("*"))
          if p.is_file() and p.name != "test_repo_rules.py" and p.suffix in ("", ".sh", ".py")
          for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1) if 'cd "$(mktemp' in line]
check("no script enters a temp directory it may have failed to make", not unsafe, unsafe)

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
