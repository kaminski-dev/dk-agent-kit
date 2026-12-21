#!/usr/bin/env python3
"""dk-guard PreToolUse hook: the Bash guard's rules on a PR, for one sent through an MCP tool (#234, #251, #262).

dk:pr ends a PR body on its `Closes #N` or `Refs #N` line, with no attribution
line after it, whatever the harness asks. The Bash guard checks `gh pr create`
and `gh pr edit`; the host's PR tools never reach it. This hook takes the MCP
tools that create or update a PR, on any server (hooks.json's matcher), and
denies a call whose `body` holds `Generated with [Claude Code]` outside a code
span or fenced block; a create whose change touches a stored-row path and
whose `body` has no `Old rows:` line; and a create whose commits add a comment
line no comment reviewer read, in a repo of the gh user; each by the Bash
guard's own test. The change is read in the session's directory, or in the
worktree on `head`, from local refs, since T3 Code's tool pushes the branch
itself. Every other call passes, and so does every call when the hook itself
fails: it fails open.
"""
import importlib.util
import json
import os
import re
import sys

PR_TOOL = re.compile(r"^mcp__.+__(?:pull_request_create|pull_request_update|create_pull_request|update_pull_request)$")


def decide(data):
    """The deny reason for a hook payload, or None to let it through."""
    tool_input = data.get("tool_input")
    if not PR_TOOL.match(str(data.get("tool_name"))) or not isinstance(tool_input, dict):
        return None
    spec = importlib.util.spec_from_file_location(
        "guard_bash", os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard-bash.py"))
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    body = tool_input.get("body")
    if isinstance(body, str) and guard.carries_attribution(body):
        return guard.ATTRIBUTION_FINDING[1]
    if "create" not in data["tool_name"].rpartition("__")[2]:
        return None
    refs = {name: tool_input[name] for name in ("base", "head") if tool_input.get(name)}
    if tool_input.get("owner") and tool_input.get("repo"):
        refs["repo"] = f"{tool_input['owner']}/{tool_input['repo']}"
    switches = guard.SwitchesBefore(None, [])
    findings = [isinstance(body, str) and guard.old_rows_finding(body, data.get("cwd"), refs, switches),
                guard.comment_review_finding(data.get("cwd"), refs, switches)]
    return " ".join(finding[1] for finding in findings if finding) or None


def main():
    try:
        reason = decide(json.load(sys.stdin))
    except Exception:
        return
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": "dk-guard: " + reason}}))


if __name__ == "__main__":
    main()
