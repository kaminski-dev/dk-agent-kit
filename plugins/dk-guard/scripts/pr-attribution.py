#!/usr/bin/env python3
"""dk-guard PreToolUse hook: the Bash guard's rules on a PR body, for one sent through an MCP tool (#234, #251).

dk:pr ends a PR body on its `Closes #N` or `Refs #N` line, with no attribution
line after it, whatever the harness asks. The Bash guard checks `gh pr create`
and `gh pr edit`; the host's PR tools never reach it. This hook takes the MCP
tools that create or update a PR, on any server (hooks.json's matcher), and
denies a call whose `body` holds `Generated with [Claude Code]` outside a code
span or fenced block, and a create whose change touches a stored-row path and
whose `body` has no `Old rows:` line, both by the Bash guard's own tests. The
change is read in the session's directory, or in the worktree on `head`. Every
other call passes, and so does every call when the hook itself fails: it fails
open.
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
    if not PR_TOOL.match(str(data.get("tool_name"))) or not isinstance(tool_input, dict) \
            or not isinstance(tool_input.get("body"), str):
        return None
    spec = importlib.util.spec_from_file_location(
        "guard_bash", os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard-bash.py"))
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    if guard.carries_attribution(tool_input["body"]):
        return guard.ATTRIBUTION_FINDING[1]
    if "create" not in data["tool_name"].rpartition("__")[2]:
        return None
    refs = {name: tool_input[name] for name in ("base", "head") if tool_input.get(name)}
    if tool_input.get("owner") and tool_input.get("repo"):
        refs["repo"] = f"{tool_input['owner']}/{tool_input['repo']}"
    finding = guard.old_rows_finding(tool_input["body"], data.get("cwd"), refs, guard.SwitchesBefore(None, []))
    return finding and finding[1]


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
