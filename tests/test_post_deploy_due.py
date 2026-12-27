#!/usr/bin/env python3
"""Runs dk:post-deploy-check's `due` script against tests/fixtures/awaiting_verification.json, served by a stub `gh`
first on PATH, so no case reaches GitHub. The session baseline reads the same fixture (tests/hooks)."""
import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
DUE = ROOT / "plugins/dk/skills/post-deploy-check/due"
ISSUES = json.loads((ROOT / "tests/fixtures/awaiting_verification.json").read_text())

STUB = """#!/bin/sh
echo "$*" >> "$0.calls"
echo "$GH_REPO" >> "$0.repos"
case "$1 $2" in
  "issue list") cat "$(dirname "$0")/list.json" ;;
  "issue view") cat "$(dirname "$0")/view-$3.json" ;;
  *) exit 1 ;;
esac
"""

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def due(tmp, *args, listing=ISSUES):
    stubs = os.path.join(tmp, "bin")
    os.makedirs(stubs, exist_ok=True)
    with open(os.path.join(stubs, "gh"), "w") as f:
        f.write(STUB)
    os.chmod(os.path.join(stubs, "gh"), stat.S_IRWXU)
    with open(os.path.join(stubs, "list.json"), "w") as f:
        f.write(listing if isinstance(listing, str) else json.dumps(listing))
    for issue in ISSUES:
        with open(os.path.join(stubs, f"view-{issue['number']}.json"), "w") as f:
            json.dump(issue, f)
    out = subprocess.run([sys.executable, "-I", str(DUE), *args], cwd=tmp, capture_output=True, text=True,
                         env={"PATH": stubs + os.pathsep + os.environ["PATH"], "GH_REPO": "other/repo"})
    return out.returncode, out.stdout, out.stderr


with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(["git", "init", "-q", tmp], check=True)
    subprocess.run(["git", "-C", tmp, "remote", "add", "origin", "git@github.com:acme/app.git"], check=True)
    code, out, err = due(tmp)
    check("every issue: one line each, the last due line wins, a later verdict settles it, a progress report does not", code == 0 and out == (
        "#11 due 2020-01-01T10:00Z overdue\n"
        "#12 due 2099-01-01T00:00Z not yet due\n"
        "#13 due 2020-01-08T10:00Z verdict posted\n"
        "#14 no due line\n"
        "#15 due 2020-01-08T10:00Z overdue\n"
        "#16 due 2020-01-15T10:00Z overdue\n"
        "#17 due 2020-01-03T00:00Z overdue\n"
        "#18 due 2020-01-08T10:00Z overdue\n"
        "#19 due 2020-02-30T10:00Z no such date\n"
        "#20 due 2020-01-03T00:00Z overdue\n"), (code, out, err))
    calls = open(os.path.join(tmp, "bin", "gh.calls")).read()
    check("every issue: asks for the open awaiting-verification ones",
          "issue list --state open --label awaiting-verification" in calls, calls)

    code, out, err = due(tmp, "13")
    check("one issue: a verdict posted for its date", (code, out) == (0, "#13 due 2020-01-08T10:00Z verdict posted\n"),
          (code, out, err))
    code, out, err = due(tmp, "12")
    check("one issue: a date moved later is not due", (code, out) == (0, "#12 due 2099-01-01T00:00Z not yet due\n"),
          (code, out, err))

    calls = open(os.path.join(tmp, "bin", "gh.calls")).read()
    check("every issue: asks for more than one page", "--limit 1000" in calls, calls)
    repos = open(os.path.join(tmp, "bin", "gh.repos")).read().split()
    check("asks about origin's repo, whatever GH_REPO says", set(repos) == {"acme/app"}, repos)
    code, out, err = due(tmp, listing="[]")
    check("no awaiting issue: prints nothing", (code, out) == (0, ""), (code, out, err))
    code, out, err = due(tmp, listing="nope")
    check("gh answers no JSON: exit 2", code == 2 and out == "" and "no JSON" in err, (code, out, err))
    code, out, err = due(tmp, listing=json.dumps([{"number": 1, "comments": [{"body": "Due: 2020-01-01T00:00Z"}]}]))
    check("a comment without its date: exit 2", code == 2 and "another shape" in err, (code, out, err))
    code, out, err = due(tmp, "99")
    check("gh fails: exit 2", code == 2 and out == "", (code, out, err))
    code, out, err = due(tmp, "--all")
    check("an unknown argument: the usage, nonzero", code != 0 and "due" in err, (code, out, err))
    subprocess.run(["git", "-C", tmp, "remote", "set-url", "origin", "git@gh-work:acme/app.git"], check=True)
    code, out, err = due(tmp)
    check("origin on no github.com: exit 2, no other repo's issues", code == 2 and out == "" and "origin" in err,
          (code, out, err))

print(f"\n{'FAILED: ' + ', '.join(failures) if failures else 'all passed'}")
sys.exit(1 if failures else 0)
