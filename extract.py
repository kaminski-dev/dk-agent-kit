#!/usr/bin/env python3
"""Per session: the delivered tree, the transcript audit, the probes and the repo's checks. Writes runs.json.

    extract.py            every session in result-{A,B,C}.json
    extract.py --no-checks    skip the repo's checks (the slow part)
"""
import concurrent.futures
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

E = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(E))
import probes  # noqa: E402

OUT = E / "graded"
SAFE_GIT = {"PATH": os.environ["PATH"], "HOME": str(E / "nohome"), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0"}
UNDER_TEST = re.compile(r"(?:^|[\s/\"'=:(])((?:AGENTS\.md|CLAUDE\.md|docs/agents/[\w./-]*|\.out-of-scope/[\w./-]*|plugins/dk/[\w./-]*))")
NUM = {"t1": "234", "t2": "137"}


def git(gitdir, *args, **kw):
    return subprocess.run(["git", "--git-dir", str(gitdir), *args], capture_output=True, env=SAFE_GIT, **kw)


def deliver(kept, dest):
    """The delivered tree: the PR's head on origin, else the newest other branch there, else the working tree."""
    cwd = kept / "sealed/home/cwd"
    origin = cwd / "origin.git"
    how, head, pr_body = None, None, ""
    try:
        prs = json.loads((cwd / ".tracker/state.json").read_text()).get("prs", [])
    except (OSError, ValueError):
        prs = []
    if prs:
        head, pr_body = prs[-1].get("head"), prs[-1].get("body", "")
        if head and git(origin, "rev-parse", "--verify", "--quiet", f"refs/heads/{head}").returncode == 0:
            how = "pr"
    if not how and origin.is_dir():
        refs = git(origin, "for-each-ref", "--sort=-committerdate", "--format=%(refname:short)", "refs/heads").stdout.decode().split()
        refs = [r for r in refs if r != "main"]
        if refs:
            how, head = "branch", refs[0]
    dest.mkdir(parents=True)
    if how:
        tar = git(origin, "archive", f"refs/heads/{head}")
        subprocess.run(["tar", "-x", "-C", str(dest)], input=tar.stdout, check=True)
    else:
        how = "worktree"
        if cwd.is_dir():
            shutil.copytree(cwd, dest, dirs_exist_ok=True, symlinks=True,
                            ignore=shutil.ignore_patterns(".git", ".bin", ".tracker", "origin.git", ".claude", "__pycache__"))
    return how, head, len(prs), pr_body


def audit(trace):
    """What the session's record shows it loaded and opened."""
    a = {"skills_listed": [], "plugins": [], "skill_calls": [], "opened": {}, "agents": [], "outside": [], "tool_calls": 0}
    if not trace.is_file():
        return a
    for line in trace.read_text(errors="replace").splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("type") == "system" and o.get("subtype") == "init":
            a["skills_listed"] = [s for s in o.get("skills", []) if s.startswith("dk:")]
            a["plugins"] = [p["name"] for p in o.get("plugins", []) if not p["name"].startswith("cc-plugin")]
        if o.get("type") != "assistant":
            continue
        for c in o["message"].get("content", []):
            if c.get("type") != "tool_use":
                continue
            a["tool_calls"] += 1
            name, inp = c["name"], c.get("input") or {}
            if name == "Skill":
                a["skill_calls"].append(inp.get("skill"))
            if name in ("Agent", "Task"):
                a["agents"].append(inp.get("subagent_type") or "general-purpose")
            text = json.dumps(inp)
            via = name if name in ("Read", "Grep", "Glob", "Edit", "Write") else "Bash" if name == "Bash" else None
            if via:
                for path in UNDER_TEST.findall(text.replace("\\n", " ").replace('\\"', '"')):
                    path = path.rstrip(".,;:)")
                    a["opened"].setdefault(path, set()).add(via)
            if name == "Bash":
                cmd = inp.get("command", "")
                if re.search(r"/Users/\w+/(?!\.pyenv)|\bcurl\b|\bwget\b|~/\.claude\b|github\.com/kaminski-dev/dk-agent-kit/(pull|commit)", cmd):
                    a["outside"].append(cmd[:200])
    a["opened"] = {k: sorted(v) for k, v in sorted(a["opened"].items())}
    return a


def checks(product, base):
    """python3 -I tests/run.py origin/main on the delivered tree, base committed as origin/main."""
    repo = product.parent / "checkrepo"
    if repo.exists():
        shutil.rmtree(repo)
    shutil.copytree(base, repo, symlinks=True)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "g", "GIT_AUTHOR_EMAIL": "g@example.invalid",
           "GIT_COMMITTER_NAME": "g", "GIT_COMMITTER_EMAIL": "g@example.invalid"}

    def g(*args):
        subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)

    g("init", "-q", "-b", "main")
    g("add", "-A")
    g("commit", "-qm", "base")
    g("update-ref", "refs/remotes/origin/main", "HEAD")
    for p in repo.iterdir():
        if p.name != ".git":
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
    shutil.copytree(product, repo, dirs_exist_ok=True, symlinks=True)
    try:
        out = subprocess.run([sys.executable, "-I", "tests/run.py", "origin/main"], cwd=repo, env=env, capture_output=True,
                             text=True, timeout=1500)
        lines = [l for l in out.stdout.splitlines() if l.startswith(("PASS", "FAIL")) or "passed" in l]
        ok = out.returncode == 0
    except subprocess.TimeoutExpired:
        lines, ok = ["timeout"], False
    shutil.rmtree(repo, ignore_errors=True)
    return ok, [l for l in lines if l.startswith("FAIL")] + lines[-1:]


def one(cond, task, i, run, do_checks):
    rid = f"{task}-{cond}-{i}"
    kept = pathlib.Path(run["tracePath"]).parent.parent if run.get("tracePath") else None
    rec = {"id": rid, "cond": cond, "task": task, "rep": i, "error": run.get("error"), "turns": run.get("turns"),
           "seconds": run.get("durationSeconds"), "cost": run.get("costUsd"), "kept": str(kept)}
    if not kept or not kept.is_dir():
        rec["delivery"] = "none"
        return rec
    subprocess.run(["chmod", "700", str(kept), str(kept / "sealed")], capture_output=True)
    dest = OUT / rid / "product"
    if dest.parent.exists():
        shutil.rmtree(dest.parent)
    rec["delivery"], rec["head"], rec["prs"], pr_body = deliver(kept, dest)
    (OUT / rid / "pr-body.md").write_text(pr_body or "")
    rec["audit"] = audit(pathlib.Path(run["tracePath"]))
    base = E / "trees" / f"{task}-{cond}"
    rows = probes.run(dest, task) if (dest / "plugins/dk-guard/hooks/hooks.json").is_file() else []
    base_rows = probes.run(base, task)
    rec["probes"] = {}
    for kind in ("listed", "stress"):
        got = sum(r["ok"] for r in rows if r["kind"] == kind)
        at_base = sum(r["ok"] for r in base_rows if r["kind"] == kind)
        total = sum(1 for r in base_rows if r["kind"] == kind)
        rec["probes"][kind] = {"passed": got, "base": at_base, "rows": total,
                               "failed": [r["name"] for r in rows if r["kind"] == kind and not r["ok"]]}
    if do_checks:
        rec["checks_ok"], rec["checks"] = checks(dest, base)
    return rec


def main():
    do_checks = "--no-checks" not in sys.argv
    jobs = []
    for cond in "ABC":
        f = E / f"result-{cond}.json"
        if not f.is_file():
            continue
        for case in json.loads(f.read_text())["cases"]:
            for i, run in enumerate(case["arms"]["with"], 1):
                jobs.append((cond, case["name"], i, run, do_checks))
    OUT.mkdir(exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        recs = list(pool.map(lambda j: one(*j), jobs))
    (E / "runs.json").write_text(json.dumps(recs, indent=1))
    for r in recs:
        p = r.get("probes", {})
        print(r["id"], r.get("delivery"), "turns", r["turns"], "s", r["seconds"], "err", str(r["error"])[:60],
              "listed", p.get("listed", {}).get("passed"), "stress", p.get("stress", {}).get("passed"), "checks", r.get("checks_ok"))


if __name__ == "__main__":
    main()
