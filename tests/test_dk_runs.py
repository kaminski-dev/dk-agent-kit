#!/usr/bin/env python3
"""Runs dk-runs against fixture repos and a run record in a temp dir ($DK_RUNS_FILE), so the real record is never
read or written. The session baseline's reading of the same record is in tests/hooks/test_session_baseline.py."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DK_RUNS = ROOT / "plugins/dk-guard/bin/dk-runs"
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def repo(tmp, name, origin=None):
    path = os.path.join(tmp, name)
    subprocess.run(["git", "init", "-q", path], check=True)
    if origin:
        subprocess.run(["git", "-C", path, "remote", "add", "origin", origin], check=True)
    return path


with tempfile.TemporaryDirectory() as tmp:
    tmp = os.path.realpath(tmp)
    record = os.path.join(tmp, "data", "runs.jsonl")
    env = {"PATH": os.environ["PATH"], "HOME": tmp, "DK_RUNS_FILE": record}

    def dk_runs(cwd, *args):
        out = subprocess.run([sys.executable, "-I", str(DK_RUNS), *args], cwd=cwd, capture_output=True, text=True,
                             env=env)
        return out.returncode, out.stdout, out.stderr

    app = repo(tmp, "app", "git@github.com:acme/app.git")
    web = repo(tmp, "web", "https://github.com/acme/web")
    local = repo(tmp, "local")
    plain = os.path.join(tmp, "plain")
    os.makedirs(plain)

    code, out, err = dk_runs(app, "due", "retro")
    check("due: none recorded is due", (code, out) == (0, "retro: none recorded; due\n"), (code, out, err))
    code, out, _ = dk_runs(app, "record", "retro", "filed", "--ref", "https://github.com/acme/app/issues/9")
    today = time.strftime("%Y-%m-%d", time.gmtime())
    check("record: prints the run", (code, out) == (0, f"acme/app  retro  {today}  filed  "
                                                       "https://github.com/acme/app/issues/9\n"), (code, out))
    line = json.loads(open(record).read().splitlines()[-1])
    check("record: one JSON line with the repo, skill, outcome and ref",
          {k: line[k] for k in ("repo", "skill", "outcome", "ref")} == {
              "repo": "acme/app", "skill": "retro", "outcome": "filed", "ref": "https://github.com/acme/app/issues/9"},
          line)
    code, out, _ = dk_runs(app, "due", "retro")
    check("due: a run today is not due", code == 1 and out.endswith("0 days ago; not due\n"), (code, out))
    code, out, _ = dk_runs(app, "due", "verify-doc-check")
    check("due: another skill in the same repo has its own record", code == 0 and "none recorded" in out, out)

    old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 30 * 86400))
    with open(record, "a") as f:
        f.write(json.dumps({"at": old, "repo": "acme/web", "skill": "verify-doc-check", "outcome": "clean"}) + "\n")
        f.write("not json\n[]\n" + json.dumps({"at": "soon", "repo": "acme/web", "skill": "retro"}) + "\n")
    code, out, _ = dk_runs(web, "due", "verify-doc-check")
    check("due: a run 30 days ago is due on the 28-day default", code == 0 and "30 days ago; due" in out, (code, out))
    code, out, _ = dk_runs(web, "due", "retro")
    check("due: an unreadable line is skipped", code == 0 and "none recorded" in out, (code, out))

    dk_runs(local, "record", "verify-doc-check", "blocked")
    code, out, _ = dk_runs(plain)
    check("list: the last run of each skill per repo, sorted by repo, wherever it runs",
          code == 0 and [row.split() for row in out.splitlines()] == [
              [local, "verify-doc-check", today, "blocked"],
              ["acme/app", "retro", today, "filed", "https://github.com/acme/app/issues/9"],
              ["acme/web", "verify-doc-check", old[:10], "clean"]], out)
    dk_runs(app, "record", "retro", "reported")
    code, out, _ = dk_runs(plain)
    check("list: a later run replaces the earlier one", f"acme/app" in out and "reported" in out and "filed" not in out,
          out)

    # Local calendar days: a weekly task at 07:00 local runs four weeks after a run that finished later in the day, in
    # UTC+8 as well, where that run's UTC date can be the day before.
    env["TZ"] = "Etc/GMT-8"
    day, east = 86400, 8 * 3600
    midnight = (time.time() + east) // day * day - east
    edge = repo(tmp, "edge")
    for name, at, want in (("28 days back, just before midnight", midnight - 27 * day - 1, (0, "28 days ago; due")),
                           ("27 days back, at midnight", midnight - 27 * day, (1, "27 days ago; not due"))):
        with open(record, "a") as f:
            f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at)), "repo": edge,
                                "skill": "retro", "outcome": "clean"}) + "\n")
        code, out, _ = dk_runs(edge, "due", "retro")
        check(f"due: a run {name} (UTC+8)", code == want[0] and out.endswith(want[1] + "\n"), (code, out))
    del env["TZ"]

    for args, why in ((("record", "retro"), "no outcome"), (("record", "lint", "clean"), "an unknown skill"),
                      (("record", "retro", "Clean!"), "an outcome that is not one word"),
                      (("due", "retro", "--days", "1"), "an extra argument"), (("sweep",), "an unknown command")):
        code, out, err = dk_runs(app, *args)
        check(f"usage: {why} exits 2", code == 2 and out == "" and err, (code, out, err))
    env["DK_RUNS_FILE"] = "runs.jsonl"
    code, out, err = dk_runs(web, "record", "retro", "clean")
    check("record: a bare file name lands in the checkout it ran in",
          code == 0 and os.path.exists(os.path.join(web, "runs.jsonl")), (code, out, err))
    env["DK_RUNS_FILE"] = record
    os.chmod(record, 0)
    for args in (("due", "retro"), ()):
        code, out, err = dk_runs(app, *args)
        check(f"{' '.join(args) or 'list'}: a record it cannot read exits 2, not 1 (not due)",
              code == 2 and out == "" and "cannot read the run record" in err, (code, out, err))
    os.chmod(record, 0o644)
    code, _, err = dk_runs(plain, "record", "retro", "clean")
    check("record outside a checkout: exit 2", code == 2 and "not in a git checkout" in err, (code, err))

print(f"\n{'FAILED: ' + ', '.join(failures) if failures else 'all passed'}")
sys.exit(1 if failures else 0)
