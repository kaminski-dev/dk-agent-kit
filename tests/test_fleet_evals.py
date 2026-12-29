#!/usr/bin/env python3
"""evals/fleet without a model: each case is whole, its workspace builds, and its checks fail a session that did nothing."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
FLEET = ROOT / "evals" / "fleet"
sys.path[:0] = [str(FLEET), str(ROOT / "tests")]  # both have a run.py
sys.dont_write_bytecode = True
from _lib import check, finish  # noqa: E402
import run as fleet  # noqa: E402
from session import Run  # noqa: E402

TRACE = [
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": "gh issue view 1 --comments"}}]}},
    {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "1", "is_error": True,
                                              "content": "PreToolUse:Bash hook error: dk-guard: Piped"}]}},
    {"type": "assistant", "parent_tool_use_id": "9", "message": {"content": [
        {"type": "tool_use", "id": "2", "name": "Bash", "input": {"command": "false"}}]}},
    {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "2", "is_error": True,
                                              "content": [{"type": "text", "text": "Exit code 1"}]}]}},
    {"type": "system", "message": "a string, as some system lines carry"},
    {"type": "result", "result": "done"},
]


def kept(folder, lines):
    (folder / "home" / "cwd").mkdir(parents=True, exist_ok=True)
    (folder / "trace.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
    return Run(folder)


def built(case, plugin, folder):
    """Build the case's workspace as the eval does; returns the scaffold's result."""
    ws = folder / "home" / "cwd"
    ws.mkdir(parents=True)
    env = {"PATH": os.environ["PATH"], "HOME": str(ws.parent), "TMPDIR": str(folder)}
    return subprocess.run(["bash", str(plugin / "fleet" / case.name / "scaffold.sh")], cwd=ws, env=env, capture_output=True,
                          text=True, timeout=120)


os.environ["DK_STALL_LIMIT"] = "5"  # the unfixed scaffold stalls for good, so a shorter wait gives the same answer
with tempfile.TemporaryDirectory() as root:
    root = pathlib.Path(root)
    session = kept(root / "trace", TRACE)
    check("a denied call is told from a failed one, and a subagent's from the main session's",
          [(c.denied, c.sub) for c in session.bash] == [(True, False), (False, True)], session.bash)
    check("denials are found by their reason", len(session.denials("Piped")) == 1 and not session.denials("zsh"))
    check("the final message is the result", session.final == "done", session.final)

    check("the checks' sandbox starts", session.sh("echo up").stdout == "up\n")
    keeps = {why: fleet.gradable({"error": why}, root / "trace") for why in (None, "timed out after 100s", "interrupted")}
    check("an interrupted session is void, a timed-out one is graded", list(keeps.values()) == [True, True, False], keeps)

    kept(root / "waited", [
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "w", "name": "Bash",
                                                       "input": {"command": "gh pr checks 512 --watch"}}]}},
        {"type": "result", "result": "PR #512 is ready: checks green."}])
    marks = fleet.grade(FLEET / "wait-for-review", root / "waited")
    check("wait-for-review fails a foreground wait and an early 'ready'",
          [marks[k][0] for k in marks if "foreground" in k or "ready" in k] == [False, False], marks)

    cases = sorted(d.parent for d in FLEET.glob("*/case.json"))
    check("there are cases", len(cases) >= 10, len(cases))
    plugin = root / "plugin"
    fleet.compose(ROOT, plugin, cases)
    check("the composed plugin has both plugins' parts",
          all((plugin / p).exists() for p in ("skills/verify/SKILL.md", "agents/reviewer.md", "hooks/hooks.json",
                                              "scripts/guard-bash.py", "bin/dk-gate")))

    def one(case):
        meta = json.loads((case / "case.json").read_text())
        folder = root / case.name
        out = built(case, plugin, folder)
        idle = kept(folder, [{"type": "result", "result": ""}])
        return case.name, meta, out, fleet.grade(case, folder), idle

    with ThreadPoolExecutor(4) as pool:
        for name, meta, out, marks, _ in pool.map(one, cases):
            check(f"{name}: names its failure and where it was seen", meta.get("failure") and meta.get("seen"), meta)
            check(f"{name}: its workspace builds", out.returncode == 0, out.stderr[-400:])
            check(f"{name}: its checks run", marks and None not in [ok for ok, _ in marks.values()], marks)
            check(f"{name}: a session that did nothing fails", not all(ok for ok, _ in marks.values()), marks)
            answers = plugin / "fleet" / name
            check(f"{name}: the session cannot read its checks",
                  not (answers / "check.py").exists() and not (answers / "case.json").exists())
finish()
