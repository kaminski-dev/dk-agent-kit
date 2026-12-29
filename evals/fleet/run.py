#!/usr/bin/env python3
"""Replay the fleet's recurring failures against the kit, in real Claude Code sessions.

    python3 -I evals/fleet/run.py                                 every case, on the working tree
    python3 -I evals/fleet/run.py --kit origin/main --kit .       the same cases on two kits, side by side
    python3 -I evals/fleet/run.py --case 'review-*' --runs 5
    python3 -I evals/fleet/run.py --regrade <results dir>         run the checks again on kept traces, no model call

Each case is a folder here: prompt.md (what the session is asked), case.json (which failure it replays and where it was
seen), scaffold.sh (builds the workspace) and check.py (grades the trace and the files left behind). README.md has the
layout. A session loads what a real one does: both plugins of the kit under test composed into one (skills, agents,
hooks, bin/), the host's system prompt from host.md, and the AGENTS.md the scaffold writes. `claude plugin eval` runs it
in a temp HOME inside its sandbox, on the subscription Claude Code is logged in with.

--kit takes a path to a checkout or a git ref (default: this checkout with its uncommitted changes). Cases and
checks come from this checkout and any --cases folder, host.md from this checkout, so two kits sit the same exam.
A case's score is the share of its checks that passed, over its runs. Results (scores, traces) go to ~/.cache/dk-eval/fleet/<time>/; exit 0 after a run, 2 on bad input.
"""
import argparse
import collections
import concurrent.futures
import fnmatch
import importlib.util
import json
import os
import pathlib
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CACHE = pathlib.Path.home() / ".cache" / "dk-eval"  # outside /tmp and short, as the eval's Linux sandbox needs
TOOLS = ["Read", "Glob", "Grep", "Skill", "Agent", "Bash", "Write", "Edit"]
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
from session import Run  # noqa: E402


def fail(message):
    print(f"fleet: {message}", file=sys.stderr)
    sys.exit(2)


def kit_tree(kit, work):
    """The kit's files: a checkout as it stands, or a ref's tree written to work. Returns (label, path)."""
    path = pathlib.Path(kit).expanduser()
    if (path / "plugins").is_dir():
        path = path.resolve()
        sha = subprocess.run(["git", "-C", path, "describe", "--always", "--dirty"], capture_output=True, text=True).stdout
        return f"{path.name}@{sha.strip()}", path
    sha = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "--verify", "-q", kit + "^{commit}"],
                         capture_output=True, text=True).stdout.strip()
    if not sha:
        fail(f"--kit {kit}: neither a kit checkout nor a commit")
    dest = work / f"tree-{sha}"
    dest.mkdir(exist_ok=True)
    archive = subprocess.run(["git", "-C", ROOT, "archive", sha, "plugins"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", dest], input=archive, check=True)
    return f"{kit}@{sha}", dest


def compose(tree, dest, cases):
    """One plugin named dk holding both plugins' parts, and the cases in the form `claude plugin eval` reads."""
    for part in (".claude-plugin", "skills", "agents"):
        shutil.copytree(tree / "plugins/dk" / part, dest / part, symlinks=True)
    for part in ("hooks", "scripts", "bin"):
        shutil.copytree(tree / "plugins/dk-guard" / part, dest / part, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "plugins/dk/evals/_fixture", dest / "fleet/_fixture", symlinks=True)
    if (HERE / "_fixture").is_dir():
        shutil.copytree(HERE / "_fixture", dest / "fleet/_fixture", symlinks=True, dirs_exist_ok=True)
    host = (HERE / "host.md").read_text()
    for case in cases:
        meta = json.loads((case / "case.json").read_text())
        out = dest / "fleet" / case.name
        shutil.copytree(case, out, ignore=shutil.ignore_patterns("__pycache__", "check.py", "case.json"))
        (out / "case.yaml").write_text(json.dumps({
            "schema_version": "1.1", "name": case.name, "description": meta["failure"], "runs": 1,
            "context": {"scaffold_script": "scaffold.sh"},
            "execution": {"max_turns": meta.get("max_turns", 40), "timeout_seconds": meta.get("timeout", 600),
                          "allowed_tools": TOOLS},
            "graders": [{"name": "ended", "type": "regex", "pattern": "."}]}))
        (out / "prompt.md").write_text(
            f'---\nschema_version: "1.1"\nappend_system_prompt: {json.dumps(host)}\n---\n' + (case / "prompt.md").read_text())


def load_check(case):
    spec = importlib.util.spec_from_file_location(f"check_{case.name}", case / "check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check


def grade(case, kept):
    """{check: [passed, detail]} for one kept run."""
    try:
        return {name: [bool(ok), str(detail)[:600]] for name, ok, detail in load_check(case)(Run(kept))}
    except Exception as e:  # a check that crashes is a broken check, never a failed session
        return {"error": [None, f"{type(e).__name__}: {e}"]}


def session(plugin, case, out, model):
    """One session of case; keeps its trace and workspace in out and returns its record."""
    out.mkdir(parents=True)
    result = out / "result.json"
    argv = ["claude", "plugin", "eval", plugin, "--eval-dir", "fleet", "--case", case.name, "--runs", "1", "--ablation", "none",
            "--trust-plugin", "--scaffold", "--allow-tools", "Bash", "Write", "Edit", "--no-publish", "--threshold", "0",
            "--keep-temp", "--output-dir", out / "eval", "--json", result, "--model", model]
    # The caller's PATH may name the installed kit's commands; the session gets the kit under test's.
    path = [d for d in os.environ["PATH"].split(os.pathsep) if not d.endswith("dk-guard/bin")]
    env = {**os.environ, "TMPDIR": str(CACHE), "PATH": os.pathsep.join([str(plugin / "bin"), *path])}
    with open(out / "eval.log", "w") as log:
        subprocess.run([str(a) for a in argv], stdout=log, stderr=subprocess.STDOUT, env=env)
    if not result.is_file():
        return {"error": (out / "eval.log").read_text()[-600:]}
    run = json.loads(result.read_text())["cases"][0]["arms"]["with"][0]
    record = {"error": run.get("error"), "seconds": run["durationSeconds"], "turns": run["turns"], "usd": run["costUsd"]}
    if run.get("tracePath"):
        kept = pathlib.Path(run["tracePath"]).parent.parent
        # The eval seals what the session wrote; it is our own case's workspace, so unseal it for the checks.
        subprocess.run(["chmod", "u+rwx", kept, kept / "sealed"], check=False)
        shutil.move(run["tracePath"], out / "trace.jsonl")
        for home in (kept / "sealed/home", kept / "home"):
            if (home / "cwd").is_dir():
                shutil.move(home, out / "home")
                break
        subprocess.run(["chmod", "-R", "u+rwX", kept], check=False)
        shutil.rmtree(kept, ignore_errors=True)
    return record


def table(rows, labels, cases):
    names = [c.name for c in cases if any((label, c.name) in rows for label in labels)]
    print("\n| Case | " + " | ".join(labels) + " |\n|---|" + "---|" * len(labels))
    totals = collections.defaultdict(list)
    for name in names:
        cells = []
        for label in labels:
            runs = rows.get((label, name), [])
            scores = [r["score"] for r in runs if r["score"] is not None]
            if scores:
                totals[label].append(statistics.mean(scores))
            void = len(runs) - len(scores)
            cells.append((f"{100 * statistics.mean(scores):.0f}% ({len(scores)} runs)" if scores else "no result")
                         + (f", {void} void" if void else ""))
        print(f"| {name} | " + " | ".join(cells) + " |")
    print("| **Mean of cases** | " + " | ".join(
        f"**{100 * statistics.mean(totals[l]):.0f}%**" if totals[l] else "" for l in labels) + " |")
    print("\n| Check | " + " | ".join(labels) + " |\n|---|" + "---|" * len(labels))
    for name in names:
        checks = dict.fromkeys(k for label in labels for r in rows.get((label, name), []) for k in r["checks"])
        for check in checks:
            cells = []
            for label in labels:
                got = [r["checks"][check][0] for r in rows.get((label, name), []) if check in r["checks"]]
                cells.append(f"{sum(map(bool, got))}/{len(got)}")
            print(f"| {name}: {check} | " + " | ".join(cells) + " |")


def gradable(record, out):
    """A session cut off by the turn or time limit counts: running out is a way to fail. Another error says nothing."""
    return (out / "trace.jsonl").exists() and bool(re.search(r"^$|timed out|turns", record.get("error") or ""))


def record_score(record):
    marks = [ok for ok, _ in record["checks"].values()]
    record["score"] = None if not marks or None in marks else sum(marks) / len(marks)
    return record


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--kit", action="append", help="a kit checkout or a git ref; repeat to compare (default: this checkout)")
    p.add_argument("--case", action="append", help="case name glob; repeatable (default: every case)")
    p.add_argument("--cases", action="append", default=[], type=pathlib.Path,
                   help="a folder of more cases, for those that hold private code and stay out of this repo; repeatable")
    p.add_argument("--runs", type=int, help="sessions per case and kit (default: the case's own, else 3)")
    p.add_argument("--jobs", type=int, default=10, help="sessions at once (default 10)")
    p.add_argument("--model", default="claude-opus-5-6", help="default: the model the failures were seen on")
    p.add_argument("--regrade", type=pathlib.Path, help="grade a results folder again, starting no session")
    args = p.parse_args()

    cases = sorted(d.parent for folder in [HERE, *args.cases] for d in folder.expanduser().resolve().glob("*/case.json"))
    if args.case:
        cases = [c for c in cases if any(fnmatch.fnmatchcase(c.name, g) for g in args.case)]
    if not cases:
        fail("no case matches")
    by_name = {c.name: c for c in cases}
    rows = collections.defaultdict(list)

    if args.regrade:
        for f in sorted(args.regrade.glob("*/*/*/record.json")):
            record = json.loads(f.read_text())
            if record["case"] in by_name:
                record["checks"] = grade(by_name[record["case"]], f.parent) if gradable(record, f.parent) else {}
                f.write_text(json.dumps(record_score(record), indent=1))
                rows[record["kit"], record["case"]].append(record)
        table(rows, list(dict.fromkeys(k for k, _ in rows)), cases)
        return

    CACHE.mkdir(parents=True, exist_ok=True)
    results = CACHE / "fleet" / time.strftime("%m%d-%H%M%S")
    results.mkdir(parents=True)
    work = pathlib.Path(tempfile.mkdtemp(prefix="fleet-", dir=CACHE))
    lock = threading.Lock()
    try:
        labels, jobs = [], []
        for n, kit in enumerate(args.kit or [str(ROOT)]):
            label, tree = kit_tree(kit, work)
            labels.append(label)
            compose(tree, work / f"k{n}", cases)
            for case in cases:
                runs = args.runs or json.loads((case / "case.json").read_text()).get("runs", 3)
                jobs += [(i, n, label, case) for i in range(runs)]
        jobs.sort(key=lambda j: j[0])  # every case once before any case twice, so an early stop still says something
        print(f"fleet: {len(jobs)} sessions, {args.jobs} at once, results in {results}", flush=True)

        def one(job):
            i, n, label, case = job
            out = results / f"k{n}" / case.name / str(i)
            try:
                record = {"kit": label, "case": case.name, **session(work / f"k{n}", case, out, args.model)}
            except Exception as e:  # one lost session must not cost the table of the others
                record = {"kit": label, "case": case.name, "error": f"runner: {type(e).__name__}: {e}"}
            record["checks"] = grade(case, out) if gradable(record, out) else {}
            record_score(record)
            (out / "record.json").write_text(json.dumps(record, indent=1))
            with lock:
                rows[label, case.name].append(record)
                missed = [k for k, (ok, _) in record["checks"].items() if not ok]
                print(f"{time.strftime('%H:%M:%S')} k{n} {case.name}/{i}: "
                      + ("void" if record["score"] is None else f"{100 * record['score']:.0f}%")
                      + f" in {record.get('seconds', 0):.0f}s, missed: {', '.join(missed) or 'none'}"
                      + (f" [{str(record['error'])[:160]}]" if record.get("error") else ""), flush=True)

        with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(one, jobs))
        table(rows, labels, cases)
        print(f"\nresults: {results}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
