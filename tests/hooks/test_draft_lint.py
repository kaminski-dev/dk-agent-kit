#!/usr/bin/env python3
"""Runs draft-lint.py as a real PreToolUse hook on Write and Edit payloads (#276).

A draft the maintainer sends by hand is a file under ~/workspace/drafts, or under the folder DK_DRAFTS_DIR names. The
hook denies a Write or Edit there that puts in text breaking a deny rule of dk-unslop, hands on that lint's hints, and
prints nothing for any other file. Each case gets a temporary HOME, so none reaches the real drafts folder.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.abspath(os.path.join(HERE, "..", "..", "plugins", "dk-guard"))
HOOK = os.path.join(PLUGIN, "scripts", "draft-lint.py")
SLOP = "# Replies for the parser PR — second round\n\nThe test now covers an empty file.\n"
CLEAN = "# Replies for the parser PR, second round\n\nThe test now covers an empty file.\n"


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def run(home, tool, tool_input, cwd=None, env=None, hook=HOOK, raw=None):
    payload = {"session_id": "test", "cwd": cwd or home, "hook_event_name": "PreToolUse", "tool_name": tool,
               "tool_input": tool_input}
    out = subprocess.run([sys.executable, "-I", hook], input=raw if raw is not None else json.dumps(payload),
                         capture_output=True, text=True, timeout=30,
                         env={"PATH": os.environ["PATH"], "HOME": home, "GH_CONFIG_DIR": os.devnull, **(env or {})})
    return out.returncode, json.loads(out.stdout) if out.stdout.strip() else None, out.stderr


def write(home, path, content=SLOP, **more):
    return run(home, "Write", {"file_path": path, "content": content}, **more)


def draft(home, name="reply.md"):
    return os.path.join(home, "workspace", "drafts", "someone-shelf", name)


def assert_denied(result, *says):
    code, out, err = result
    assert (code, err) == (0, ""), (code, err)
    spec = (out or {}).get("hookSpecificOutput", {})
    assert spec.get("hookEventName") == "PreToolUse" and spec.get("permissionDecision") == "deny", out
    reason = spec["permissionDecisionReason"]
    assert reason.startswith("dk-guard: ") and all(phrase in reason for phrase in says), reason


def assert_passes(result):
    assert result == (0, None, ""), result


def case_a_write_that_breaks_a_deny_rule_is_denied_and_the_rewritten_text_is_written(home):
    assert_denied(write(home, draft(home)), "dk:unslop", "draft (reply.md), line 1: rule 13 ", "`PR — second`")
    assert_passes(write(home, draft(home), CLEAN))


def case_an_edit_is_judged_on_the_text_it_puts_in(home):
    path = put(draft(home), "It ran — then stopped.\n\nThe chart holds.\n")
    edit = {"file_path": path, "old_string": "The chart holds."}
    assert_denied(run(home, "Edit", {**edit, "new_string": "One point.\n\nThe chart → the table."}),
                  "text put into the draft (reply.md), line 3: rule 33 ")
    assert_passes(run(home, "Edit", {**edit, "new_string": "The table holds."}))
    assert_passes(run(home, "Edit", {**edit, "old_string": "stopped", "new_string": "ended"}))


def case_an_edit_inside_a_fenced_block_of_the_draft_passes(home):
    path = put(draft(home), "The log:\n\n```\nstep one\nstep two\n```\n\nAll steps ran.\n")
    edit = {"file_path": path, "old_string": "step two", "new_string": "step two → three"}
    assert_passes(run(home, "Edit", edit))
    assert_denied(run(home, "Edit", {**edit, "old_string": "All steps ran.", "new_string": "All → ran."}), "rule 33 ")
    put(path, "The log:\n\n```\nstep\n```\n\nEach step ran.\n")
    edit = {"file_path": path, "old_string": "step", "new_string": "a → b"}
    assert_denied(run(home, "Edit", {**edit, "replace_all": True}), "rule 33 ")
    assert_passes(run(home, "Edit", edit))


CASES = [v for k, v in list(globals().items()) if k.startswith("case_")]


def main():
    failed = 0
    for case in CASES:
        with tempfile.TemporaryDirectory(prefix="dk-drafts-") as home:
            try:
                case(os.path.realpath(home))
                print(f"ok   {case.__name__[5:]}")
            except Exception as e:
                failed += 1
                print(f"FAIL {case.__name__[5:]}: {e!r}")
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
