#!/usr/bin/env python3
"""dk-guard PreToolUse hook: the Bash guard's rules on a PR and on an issue comment, for one sent through an MCP tool
(#234, #251, #262, #274).

dk:pr ends a PR body on its `Closes #N` or `Refs #N` line, with no attribution
line after it, whatever the harness asks. The Bash guard checks `gh pr create`
and `gh pr edit`; the host's PR tools never reach it. This hook takes the MCP
tools that create or update a PR or comment on an issue, on any server (hooks.json's matcher), and
denies a create or update whose `body` holds `Generated with [Claude Code]` outside a code
span or fenced block; a create whose change touches a stored-row path and
whose `body` has no `Old rows:` line; and a create whose commits add a comment
line no comment reviewer read, in a repo of the gh user; and a create or an issue
comment whose `body` breaks a deny rule of dk-unslop, whose hints it hands on; each
by the Bash guard's own test. A PR update is not linted, since no past one broke a
rule (.out-of-scope/unhit-guard-shapes.md). The change is read in the session's directory, or in the
worktree on `head`, from local refs, since T3 Code's tool pushes the branch
itself. Every other call passes, and so does every call when the hook itself
fails: it fails open.
"""
import importlib.util
import json
import os
import re
import sys

TOOL = re.compile(r"^mcp__.+__(?:pull_request_create|pull_request_update|create_pull_request|update_pull_request|comment_on_issue|add_issue_comment)$")


def decide(data):
    """("deny" or "hint", the reason) for a hook payload, or None to let it through."""
    tool_input = data.get("tool_input")
    if not TOOL.match(str(data.get("tool_name"))) or not isinstance(tool_input, dict):
        return None
    spec = importlib.util.spec_from_file_location(
        "guard_bash", os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard-bash.py"))
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    tool, body, cwd = data["tool_name"].rpartition("__")[2], tool_input.get("body"), data.get("cwd")
    comments, creates = "comment" in tool, "create" in tool
    findings = []
    if isinstance(body, str) and not comments and guard.carries_attribution(body):
        findings.append(guard.ATTRIBUTION_FINDING)
    if isinstance(body, str) and (comments or creates):
        findings += guard.lint_findings([("comment" if comments else "PR body", body, False, cwd)])
    if creates:
        refs = {name: tool_input[name] for name in ("base", "head") if tool_input.get(name)}
        if tool_input.get("owner") and tool_input.get("repo"):
            refs["repo"] = f"{tool_input['owner']}/{tool_input['repo']}"
        switches = guard.SwitchesBefore(None, [])
        findings += filter(None, [isinstance(body, str) and guard.old_rows_finding(body, cwd, refs, switches),
                                  guard.comment_review_finding(cwd, refs, switches)])
    for level in ("deny", "hint"):
        if reasons := [reason for found, reason in findings if found == level]:
            return level, " ".join(reasons)
    return None


def main():
    try:
        found = decide(json.load(sys.stdin))
    except Exception:
        return
    if found:
        level, reason = found
        answer = {"permissionDecision": "deny", "permissionDecisionReason": "dk-guard: " + reason} if level == "deny" \
            else {"additionalContext": reason}
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **answer}}))


if __name__ == "__main__":
    main()
