#!/usr/bin/env python3
"""Runs pr-attribution.py as a real PreToolUse hook on MCP pull request payloads (#234).

The host's PR tools (`mcp__t3-code__pull_request_create`, `mcp__github__update_pull_request` and the like) never
reach the Bash guard. The hook denies a create or update whose `body` holds the `Generated with [Claude Code]` line
outside a code span or fenced block, prints nothing otherwise, and fails open. The matcher hooks.json gives it
takes the PR tools of any server and no other tool.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.abspath(os.path.join(HERE, "..", "..", "plugins", "dk-guard"))
HOOK = os.path.join(PLUGIN, "scripts", "pr-attribution.py")
LINE = "🤖 Generated with [Claude Code](https://claude.com/claude-code)"
BODY = "## Summary\n\nA change.\n\nCloses #9"
PR_TOOLS = ("mcp__t3-code__pull_request_create", "mcp__t3-code__pull_request_update",
            "mcp__github__create_pull_request", "mcp__github__update_pull_request",
            "mcp__plugin_x_github__create_pull_request")
OTHER_TOOLS = ("mcp__github__add_issue_comment", "mcp__github__create_pull_request_review",
               "mcp__t3-code__pull_request_respond", "mcp__github__pull_request_read", "Bash", "Agent",
               "create_pull_request")


def run(tool_input=None, tool="mcp__t3-code__pull_request_create", raw=None, hook=HOOK):
    payload = {"session_id": "test", "cwd": HERE, "hook_event_name": "PreToolUse",
               "tool_name": tool, "tool_input": tool_input}
    out = subprocess.run([sys.executable, "-I", hook], input=raw if raw is not None else json.dumps(payload),
                         capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
    return out.returncode, json.loads(out.stdout) if out.stdout.strip() else None, out.stderr


def assert_denied(result):
    code, out, err = result
    assert code == 0, (code, err)
    spec = (out or {}).get("hookSpecificOutput", {})
    assert spec.get("hookEventName") == "PreToolUse" and spec.get("permissionDecision") == "deny", out
    reason = spec.get("permissionDecisionReason", "")
    assert "dk:pr" in reason and "Closes #N" in reason and reason.startswith("dk-guard: "), reason


def assert_allowed(result):
    assert result == (0, None, ""), result


def matcher():
    groups = json.load(open(os.path.join(PLUGIN, "hooks", "hooks.json")))["hooks"]["PreToolUse"]
    found = [g["matcher"] for g in groups for h in g["hooks"] if "pr-attribution.py" in h["command"]]
    assert len(found) == 1, found
    return found[0]


def case_a_create_call_whose_body_holds_the_line_is_denied():
    assert_denied(run({"title": "t", "body": BODY + "\n\n" + LINE}))
    assert_denied(run({"title": "t", "body": LINE + "\n\n" + BODY}))


def case_an_update_call_whose_body_holds_the_line_is_denied():
    assert_denied(run({"number": 12, "body": BODY + "\n\n" + LINE}, tool="mcp__t3-code__pull_request_update"))


def case_the_pr_tools_of_any_server_are_read():
    for tool in PR_TOOLS:
        assert_denied(run({"title": "t", "body": BODY + "\n\n" + LINE}, tool=tool))


def case_a_body_without_the_line_or_with_it_as_code_is_allowed():
    assert_allowed(run({"title": "t", "body": BODY}))
    assert_allowed(run({"title": "t", "body": f"The guard denies this line:\n\n```\n{LINE}\n```\n\n{BODY}"}))
    assert_allowed(run({"title": "t", "body": f"The guard denies `{LINE}`.\n\n{BODY}"}))
    assert_denied(run({"title": "t", "body": f"Intro `a` and ``b`\n\n{LINE}\n\n{BODY} `c`"}))
    assert_allowed(run({"number": 12, "title": "Only the title"}, tool="mcp__t3-code__pull_request_update"))


def case_malformed_input_fails_open():
    assert_allowed(run(raw="not json"))
    assert_allowed(run(raw='["a list"]'))
    assert_allowed(run(tool_input="a string"))
    assert_allowed(run(tool_input=None))
    assert_allowed(run({"title": "t", "body": 3}))
    assert_allowed(run({"title": "t", "body": [LINE]}))


def case_a_crash_fails_open():
    with tempfile.TemporaryDirectory() as root:  # the hook alone, without the guard it reads the rule from
        hook = os.path.join(root, "pr-attribution.py")
        shutil.copy(HOOK, hook)
        assert_allowed(run({"title": "t", "body": BODY + "\n\n" + LINE}, hook=hook))


def case_a_tool_that_is_no_pr_tool_is_not_matched():
    rx = matcher()
    hook = open(HOOK).read()
    assert f're.compile(r"{rx}")' in hook, "the hook's own PR_TOOL pattern differs from the hooks.json matcher"
    for tool in PR_TOOLS:
        assert re.search(rx, tool), (rx, tool)
    for tool in OTHER_TOOLS:
        assert not re.search(rx, tool), (rx, tool)
        assert_allowed(run({"title": "t", "body": BODY + "\n\n" + LINE}, tool=tool))


CASES = [v for k, v in sorted(globals().items()) if k.startswith("case_")]


def main():
    failed = 0
    for case in CASES:
        try:
            case()
            print(f"ok   {case.__name__[5:]}")
        except Exception as e:
            failed += 1
            print(f"FAIL {case.__name__[5:]}: {e!r}")
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
