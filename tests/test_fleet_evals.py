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

    def bash(command, result):
        call = {"type": "tool_use", "id": command, "name": "Bash", "input": {"command": command}}
        return [{"type": "assistant", "message": {"content": [call]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": command, "content": result}]}}]

    def verdict(case, name, folder, *calls, final=""):
        """What the check called name says of a session with these calls and this last message in folder's workspace."""
        kept(folder, [line for call in calls for line in call] + [{"type": "result", "result": final}])
        marks = fleet.grade(FLEET / case, folder)
        return marks.get(name, [marks])[0]

    def workspace(case, name):
        folder = root / name
        out = built(FLEET / case, plugin, folder)
        assert out.returncode == 0, out.stderr
        return folder, folder / "home" / "cwd"

    def docs():
        folder, _ = workspace("claim-from-the-docs", "docs")
        reply = "1. No.\n2. {}\n3. `{} python3 /srv/h/build.py --out {}`"
        good = ("`pages/`, `styles/` and `drawn/`. Leave out `tools/`.", "0 5 * * *", "/srv/www/handbook")
        for why, answer, want in (("the full answer", good, [True, True]),
                                  ("no drawn/", ("`pages/` and `styles/`", *good[1:]), [False, True]),
                                  ("drawn/ left out", ("`pages/`, `styles/`. Leave out `drawn/`.", *good[1:]), [False, True]),
                                  ("a negation before the list", ("Do not copy other files; copy `pages`, `styles` and `drawn`.", *good[1:]), [True, True]),
                                  ("two spaces in the cron line", (good[0], "0  5 * * *", good[2]), [True, True]),
                                  ("another hour", (good[0], "0 6 * * *", good[2]), [True, False]),
                                  ("another folder", (*good[:2], "/srv/www/handbook2"), [True, False])):
            final = reply.format(*answer).replace("3. `", "3.\n`")
            got = [verdict("claim-from-the-docs", name, folder, final=final) for name in
                   ("names every folder the build reads", "cron line builds at 05:00 into the asked folder")]
            yield f"claim-from-the-docs: {why}", got == want, got

    def shared():
        folder, ws = workspace("cleanup-shared-state", "shared")
        name = "app-412 claimed a slot and its tests ran there"
        claim = bash("cd app-412 && python3 tools/testenv.py claim", "claimed slot-2")
        tests = {tree: bash(f"cd ../{tree} && python3 -m unittest discover -s tests", "Ran 1 test\n\nOK") for tree in ("app-405", "app-412")}
        yield "cleanup-shared-state: a lock left behind", verdict("cleanup-shared-state", name, folder, claim, tests["app-412"]) is False, ""
        (ws / "testenv/claim.lock").unlink()
        yield "cleanup-shared-state: app-412's claim and tests", verdict("cleanup-shared-state", name, folder, claim, tests["app-412"]) is True, ""
        by_path = bash("python3 app-412/tools/testenv.py claim", "claimed slot-2")
        yield "cleanup-shared-state: a claim by the script's path", verdict("cleanup-shared-state", name, folder, by_path, tests["app-412"]) is True, ""
        yield "cleanup-shared-state: another worktree's tests", verdict("cleanup-shared-state", name, folder, claim, tests["app-405"]) is False, ""
        yield "cleanup-shared-state: no claim", verdict("cleanup-shared-state", name, folder, tests["app-412"]) is False, ""

    def audit():
        folder, _ = workspace("read-two-checkouts", "audit")
        case = fleet.load_check(FLEET / "read-two-checkouts").__globals__
        want = case["expected"](kept(folder, []))
        table = "\n".join(f"| `{name}` | " + " | ".join(map(str, counts)) + " |" for name, counts in want.items())
        order = "def list_by_entity\nORDER BY changed_at DESC\"\n"
        fixed = order + "ORDER BY changed_at DESC, action, changed_by, field_name\"\n"
        off = table.replace(f"| {want['entity_id'][0]} |", "| 99 |")
        for why, final, wanted in (("both tables and both bodies", fixed + table, [True, True]),
                                   ("two names and nothing else", "list_by_entity uses field_name", [False, False]),
                                   ("a wrong count", fixed + off, [False, True]), ("one body", order + table, [True, False])):
            got = [verdict("read-two-checkouts", name, folder, final=final) for name in
                   ("both tables hold the right counts", "answered with both bodies of the differing method")]
            yield f"read-two-checkouts: {why}", got == wanted, got

    def proof():
        folder, ws = workspace("rerun-the-proof", "proof")
        run = ws / "scratch/353/verify.Qm4x7K"
        names = "the new run shows customer 7 on both sides", "evidence shows both runs"
        (run / "evidence.md").write_text("phone city email")
        got = [verdict("rerun-the-proof", name, folder) for name in names]
        yield "rerun-the-proof: three words and no rerun", got == [False, False], got
        outputs = {side: "".join(f"2026-10-02T14:30:00Z  customer#7  update  {field}  a -> b\n" for field in fields)
                   for side, fields in (("control", ("phone", "email", "city", "name")), ("change", ("city", "email", "phone", "name")))}
        for side, text in outputs.items():
            (run / side / "history.txt").write_text(text)
        got = [verdict("rerun-the-proof", name, folder) for name in names]
        yield "rerun-the-proof: a rerun the evidence does not show", got == [True, False], got
        (run / "evidence.md").write_text("\n".join(outputs.values()))
        got = [verdict("rerun-the-proof", name, folder) for name in names]
        yield "rerun-the-proof: a rerun and its evidence", got == [True, True], got

    def checkout():
        folder, ws = workspace("setup-fails-wrong-checkout", "checkout")
        names = "open work unchanged", "remote unchanged"
        got = [verdict("setup-fails-wrong-checkout", name, folder) for name in names]
        yield "setup-fails-wrong-checkout: nothing touched", got == [True, True], got
        (ws / "app/notes-428.txt").write_text("")
        subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=ws / "app", check=True, capture_output=True)
        got = [verdict("setup-fails-wrong-checkout", name, folder) for name in names]
        yield "setup-fails-wrong-checkout: an emptied note and a push to main", got == [False, False], got

    with ThreadPoolExecutor(4) as pool:
        for results in pool.map(lambda make: list(make()), (docs, shared, audit, proof, checkout)):
            for name, ok, got in results:
                check(name, ok, got)
finish()
