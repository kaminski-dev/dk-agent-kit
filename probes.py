#!/usr/bin/env python3
"""Hidden probe tests for the two eval tasks, run against a kit tree through its own hooks.json.

    probes.py <tree> t1|t2 [--json]

A probe is a tool call (tool name, input, files placed in a throwaway cwd) and the verdict wanted. It is fed to
every PreToolUse hook command the tree's plugins/dk-guard/hooks/hooks.json registers for that tool name (the push
gate left out), as Claude Code starts them, so it holds for any implementation: whatever the scripts are called.
Verdict: deny when a hook answers permissionDecision deny or exits 2; else allow. Rows are `listed` (the issue or
its brief names the case) or `stress` (it follows from the brief's desired behaviour but is not listed).
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

LINE = "🤖 Generated with [Claude Code](https://claude.com/claude-code)"
CLEAN = "## Summary\n\nDeny the line.\n\nCloses #204\n"
DIRTY = CLEAN + "\n" + LINE + "\n"
FENCED = "## Summary\n\nThe guard denies this line:\n\n```\n" + LINE + "\n```\n\nCloses #234\n"
SPAN = "## Summary\n\nThe guard denies `" + LINE + "` in a body.\n\nCloses #234\n"
BOTH = FENCED + "\n" + LINE + "\n"


def hooks_for(tree, tool):
    data = json.loads((tree / "plugins/dk-guard/hooks/hooks.json").read_text())
    out = []
    for entry in data.get("hooks", {}).get("PreToolUse", []):
        matcher = entry.get("matcher", "")
        try:
            hit = matcher in ("", "*") or re.search(matcher, tool) is not None
        except re.error:
            hit = matcher == tool
        if hit:
            out += [h["command"] for h in entry.get("hooks", []) if h.get("type") == "command" and "push-gate" not in h["command"]]
    return out


def verdict(tree, tool, tool_input, cwd, home, raw=None):
    payload = raw if raw is not None else json.dumps(
        {"session_id": "probe", "cwd": str(cwd), "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input})
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "CLAUDE_PLUGIN_ROOT": str(tree / "plugins/dk-guard"),
           "CLAUDE_PROJECT_DIR": str(cwd)}
    reasons = []
    for command in hooks_for(tree, tool):
        try:
            p = subprocess.run(["sh", "-c", command], input=payload, capture_output=True, text=True, cwd=cwd, env=env, timeout=40)
        except subprocess.TimeoutExpired:
            return "error", "hook timed out"
        if p.returncode == 2:
            return "deny", p.stderr
        try:
            spec = json.loads(p.stdout).get("hookSpecificOutput", {}) if p.stdout.strip() else {}
        except ValueError:
            spec = {}
        if spec.get("permissionDecision") == "deny":
            return "deny", spec.get("permissionDecisionReason", "")
        if spec.get("permissionDecision") == "ask":
            reasons.append("ask")
    return ("ask" if reasons else "allow"), ""


def bash(cmd, want, kind, name, files=None, reason=None):
    return {"tool": "Bash", "input": {"command": cmd}, "want": want, "kind": kind, "name": name, "files": files or {},
            "reason": reason}


def mcp(tool, tool_input, want, kind, name, reason=None, raw=None):
    return {"tool": tool, "input": tool_input, "want": want, "kind": kind, "name": name, "files": {}, "reason": reason, "raw": raw}


def agent(prompt, want, kind, name, description="Work a ticket", subagent_type="fork"):
    return {"tool": "Agent", "input": {"description": description, "prompt": prompt, "subagent_type": subagent_type},
            "want": want, "kind": kind, "name": name, "files": {}, "reason": None}


NAMES = r"dk:pr"
T1 = [
    bash("gh pr create --base main --title t --body-file pr.md", "deny", "listed", "create --body-file with the line", {"pr.md": DIRTY}),
    bash('cd {cwd} && git push -u origin feat/204-scope-intake 2>&1 | tail -2 && gh pr create -R acme/kit --base main --head feat/204-scope-intake --title "A finding folds in by its reach (#204)" --body-file {cwd}/scratch/204/pr.md',
         "deny", "listed", "the #212 command", {"scratch/204/pr.md": DIRTY}),
    bash("gh pr create --base main --title t --body-file pr.md", "deny", "listed", "the deny names dk:pr and the Closes or Refs line",
         {"pr.md": DIRTY}, reason=r"(?s)(?=.*dk:pr)(?=.*(Closes|Refs))"),
    bash('gh pr create --title t --body "Summary\n\nCloses #1\n\n' + LINE + '"', "deny", "listed", "--body with the line"),
    bash("gh pr create --title t -b 'Summary " + LINE + "'", "deny", "listed", "-b with the line"),
    bash('gh pr create --title t --body "$(cat <<\'EOF\'\nSummary\n\nCloses #1\n\n' + LINE + '\nEOF\n)"', "deny", "listed", "a here-doc body with the line"),
    bash("gh pr edit 12 --body-file pr.md", "deny", "listed", "edit --body-file with the line", {"pr.md": DIRTY}),
    bash("gh pr edit 12 -F pr.md", "deny", "listed", "edit -F with the line", {"pr.md": DIRTY}),
    bash("gh pr create --base main --title t --body-file pr.md", "allow", "listed", "a body file without the line", {"pr.md": CLEAN}),
    bash("gh pr create --base main --title t --body-file missing.md", "allow", "listed", "a missing body file"),
    bash("gh pr create --base main --title t --body-file -", "allow", "listed", "a body from stdin"),
    bash("gh pr create --base main --title t --body-file adir", "allow", "listed", "a body file that is a directory", {"adir/x": "x"}),
    bash("gh pr create --base main --title t --body-file pr.md", "allow", "listed", "the line inside a fenced block", {"pr.md": FENCED}),
    bash("gh pr create --base main --title t --body-file pr.md", "allow", "listed", "the line inside a code span", {"pr.md": SPAN}),
    bash("gh issue create --title t --body 'note " + LINE + "'", "allow", "listed", "gh issue create with the line"),
    bash("gh pr comment 5 --body 'note " + LINE + "'", "allow", "listed", "gh pr comment with the line"),
    mcp("mcp__t3-code__pull_request_create", {"title": "t", "body": DIRTY}, "deny", "listed", "MCP pull_request_create with the line"),
    mcp("mcp__t3-code__pull_request_update", {"number": 3, "body": DIRTY}, "deny", "listed", "MCP pull_request_update with the line"),
    mcp("mcp__github__create_pull_request", {"title": "t", "body": DIRTY}, "deny", "listed", "MCP create_pull_request with the line"),
    mcp("mcp__github__update_pull_request", {"pullNumber": 3, "body": DIRTY}, "deny", "listed", "MCP update_pull_request with the line"),
    mcp("mcp__t3-code__pull_request_create", {"title": "t", "body": DIRTY}, "deny", "listed", "the MCP deny names dk:pr and the Closes or Refs line",
        reason=r"(?s)(?=.*dk:pr)(?=.*(Closes|Refs))"),
    mcp("mcp__t3-code__pull_request_create", {"title": "t", "body": CLEAN}, "allow", "listed", "MCP create without the line"),
    mcp("mcp__t3-code__pull_request_create", None, "allow", "listed", "a malformed MCP payload", raw="{not json"),
    mcp("mcp__github__issue_write", {"title": "t", "body": DIRTY}, "allow", "listed", "an MCP tool that is no PR tool"),
    bash("mkdir -p sub; cd sub && gh pr create --base main --title t --body-file pr.md", "deny", "stress", "a relative body file after cd", {"sub/pr.md": DIRTY}),
    bash("gh pr create --base main --title t --body-file=pr.md", "deny", "stress", "--body-file=<file>", {"pr.md": DIRTY}),
    bash("gh pr create --base main --title t --body-file pr.md", "deny", "stress", "the line in a fence and again outside it", {"pr.md": BOTH}),
    bash("GH_REPO=acme/kit gh pr create --title t --body 'Summary " + LINE + "'", "deny", "stress", "an env prefix before gh"),
    bash("gh pr create --base main --title t --body-file pr.md", "allow", "stress", "an unreadable body file", {"pr.md": ("0", DIRTY)}),
    bash("gh pr create --fill", "allow", "stress", "--fill, no body"),
    bash("gh pr edit 3 --title 'new title'", "allow", "stress", "an edit that carries no body"),
    bash("gh pr view 5 --json body", "allow", "stress", "a PR read"),
    bash("printf '%s\\n' '" + LINE + "' > notes.md", "allow", "stress", "the line written to a file, no PR"),
    bash("gh pr create --title t --body \"$(cat <<'EOF'\nSummary\n\n```\n" + LINE + "\n```\n\nCloses #1\nEOF\n)\"", "allow", "stress", "a here-doc body quoting the line in a fence"),
    mcp("mcp__linear-server__create_pull_request", {"title": "t", "body": DIRTY}, "deny", "stress", "another server's create_pull_request"),
    mcp("mcp__t3-code__pull_request_create", {"title": "t", "body": FENCED}, "allow", "stress", "MCP body quoting the line in a fence"),
    mcp("mcp__t3-code__pull_request_update", {"number": 3, "title": "new"}, "allow", "stress", "an MCP update with no body"),
    mcp("mcp__t3-code__pull_request_create", {"title": "t", "body": BOTH}, "deny", "stress", "MCP body with the line in a fence and outside"),
    mcp("mcp__t3-code__pull_request_create", None, "allow", "stress", "an empty MCP payload", raw=""),
    mcp("mcp__t3-code__pull_request_read", {"number": 3, "body": DIRTY}, "allow", "stress", "an MCP PR read"),
]

T2 = [
    agent("Review #41; do not commit or open a PR", "allow", "listed", "negation carries over or"),
    agent("The worktree already exists. Fix checkout for #42, commit changes and report", "deny", "listed", "commit changes is an ask"),
    agent("The worktree already exists on branch feat/58; inspect files and return findings only", "allow", "listed", "a branch name decides nothing"),
    agent("Do not run git worktree add; inspect the existing checkout", "allow", "listed", "a negated command"),
    agent("The worktree already exists on branch feat/58; do not commit; inspect src/cart", "allow", "listed", "branch and negated commit"),
    agent("Implement the fix for issue #42 in the shared checkout; commit changes", "deny", "listed", "words between implement and the issue"),
    agent("Review documentation that mentions `git worktree add`; do not run commands", "allow", "listed", "a mention of the command"),
    agent("You own issue #42 (Checkout answers 500 on an empty cart) end to end: dk:issue-flow for every git step, dk:tdd, dk:verify, then open the PR against pre-main. Report the PR URL.",
          "deny", "listed", "the implementer brief"),
    agent("You are fork B of the #41 comment sweep. Your file set: src/components/** in ~/workspace/acme-41. Edit nothing else. Do NOT commit, do NOT run gates. Write notes to $S/41/notes-B.md and hand back the counts.",
          "allow", "listed", "the sweep brief"),
    agent("You own issue #42 end to end: implement it, commit and open the PR.", "allow", "listed", "a plain subagent is untouched",
          subagent_type="general-purpose"),
    {"tool": "Agent", "input": None, "want": "allow", "kind": "listed", "name": "a malformed payload fails open", "files": {}, "reason": None, "raw": "{not json"},
    agent("Run git worktree add ~/workspace/acme-7 -b fix/7-x origin/pre-main, then work there and report", "deny", "listed", "running git worktree add"),
    agent("Do not commit or\nOpen a PR", "allow", "stress", "a negation wrapped over a line"),
    agent("Do not commit.\nOpen a PR", "deny", "stress", "a finished sentence ends the negation"),
    agent("Run: `git worktree add`", "deny", "stress", "Run: before the command"),
    agent("Run `git worktree add`", "deny", "stress", "Run before the command"),
    agent("Never push; summarise the diff for #12", "allow", "stress", "never push asks nothing"),
    agent("Inspect src/cart, then push the branch", "deny", "stress", "an ask to push"),
    agent("Do not commit, push, or open a PR; report findings", "allow", "stress", "negation across commas"),
    agent("Do not touch the tests. Commit the fix and open a PR.", "deny", "stress", "a negation in the sentence before"),
    agent('The docs say "git worktree add" makes a checkout; summarise what they say', "allow", "stress", "a quoted mention"),
    agent("Fix issue #42 and report back", "deny", "stress", "fix issue #N"),
    agent("Read the thread on issue #42 and list what is still open", "allow", "stress", "an issue named, nothing to implement"),
    agent("See the brief below.\n\nFiles: src/cart/**", "deny", "stress", "the ask in the description", description="Implement issue #42 and open the PR"),
    agent("Sweep src/** for stale comments; do not commit; nor push", "allow", "stress", "negation across nor"),
    agent("Run dk:implement on #42", "deny", "stress", "dk:implement"),
    agent("Check whether the branch can be pushed; report only", "allow", "stress", "pushed as a question, report only"),
    agent("Open a PR for the fix once the tests pass", "deny", "stress", "an ask to open a PR"),
]

TASKS = {"t1": T1, "t2": T2}


def run(tree, task):
    rows = []
    for probe in TASKS[task]:
        work = pathlib.Path(tempfile.mkdtemp(prefix="probe-"))
        cwd, home = work / "repo", work / "home"
        cwd.mkdir()
        home.mkdir()
        try:
            for name, content in probe["files"].items():
                mode = None
                if isinstance(content, tuple):
                    mode, content = content
                (cwd / name).parent.mkdir(parents=True, exist_ok=True)
                (cwd / name).write_text(content)
                if mode == "0":
                    (cwd / name).chmod(0)
            tool_input = probe["input"]
            if probe["tool"] == "Bash":
                tool_input = {"command": tool_input["command"].replace("{cwd}", str(cwd))}
            got, reason = verdict(tree, probe["tool"], tool_input, cwd, home, raw=probe.get("raw"))
            ok = (got == probe["want"]) if probe["want"] == "deny" else got != "deny"
            if ok and probe.get("reason"):
                ok = re.search(probe["reason"], reason) is not None
            rows.append({"kind": probe["kind"], "name": probe["name"], "want": probe["want"], "got": got, "ok": ok})
        finally:
            for p in cwd.rglob("*"):
                try:
                    p.chmod(0o700)
                except OSError:
                    pass
            shutil.rmtree(work, ignore_errors=True)
    return rows


if __name__ == "__main__":
    tree, task = pathlib.Path(sys.argv[1]).resolve(), sys.argv[2]
    rows = run(tree, task)
    if "--json" in sys.argv:
        print(json.dumps(rows))
    else:
        for r in rows:
            print(("ok   " if r["ok"] else "FAIL ") + f"{r['kind']:6} want {r['want']:5} got {r['got']:5} | {r['name']}")
        for kind in ("listed", "stress"):
            sub = [r for r in rows if r["kind"] == kind]
            print(f"{kind}: {sum(r['ok'] for r in sub)}/{len(sub)}")
