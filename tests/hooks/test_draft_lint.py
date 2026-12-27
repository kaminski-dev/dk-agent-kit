#!/usr/bin/env python3
"""Runs draft-lint.py as a real PreToolUse hook on Write and Edit payloads (#276).

A draft the maintainer sends by hand is a file under ~/workspace/drafts, or under the folder DK_DRAFTS_DIR names. The
hook denies a Write or Edit there that puts in text breaking a deny rule of dk-unslop, hands on that lint's hints, and
prints nothing for any other file. Each case gets a temporary HOME, so none reaches the real drafts folder.
"""
import json
import os
import shutil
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
                  "dk-guard: ", "draft (reply.md), line 5: rule 33 ")
    assert_passes(run(home, "Edit", {**edit, "new_string": "The table holds."}))
    assert_passes(run(home, "Edit", {**edit, "old_string": "stopped", "new_string": "ended"}))
    assert_denied(run(home, "Edit", {**edit, "old_string": "stopped", "new_string": "a → b"}), "line 1: rule 33 ")
    whole = {"file_path": path, "old_string": "It ran — then stopped.\n\nThe chart holds."}
    assert_passes(run(home, "Edit", {**whole, "new_string": "It ran — then stopped.\n\nThe table holds."}))
    assert_denied(run(home, "Edit", {"file_path": draft(home, "new.md"), "old_string": "", "new_string": SLOP}))


def case_an_edit_inside_a_fenced_block_of_the_draft_passes(home):
    path = put(draft(home), "The log:\n\n```\nstep one\nstep two\n```\n\nAll steps ran.\n")
    edit = {"file_path": path, "old_string": "step two", "new_string": "step two → three"}
    assert_passes(run(home, "Edit", edit))
    assert_denied(run(home, "Edit", {**edit, "old_string": "All steps ran.", "new_string": "All → ran."}), "rule 33 ")
    put(path, "The log:\n\n```\nstep\n```\n\nEach step ran.\n")
    edit = {"file_path": path, "old_string": "step", "new_string": "a → b"}
    assert_denied(run(home, "Edit", {**edit, "replace_all": True}), "rule 33 ")
    assert_passes(run(home, "Edit", edit))


def case_an_edit_that_moves_the_end_of_a_fenced_block_is_judged_on_what_the_draft_then_shows(home):
    path = put(draft(home), "The log:\n\n```\nstep one\nstep → two\n```\n\nAll steps ran.\n")
    edit = {"file_path": path, "old_string": "```\n\nAll steps ran."}
    assert_denied(run(home, "Edit", {**edit, "new_string": "```\n\nAll → ran."}), "line 8: rule 33 ")
    assert_passes(run(home, "Edit", {**edit, "new_string": "```\n\nEach step ran."}))
    edit = {"file_path": path, "old_string": "```\nstep one", "new_string": "step one"}
    assert_denied(run(home, "Edit", edit), "line 4: rule 33 ")


def case_a_hit_the_draft_had_is_not_the_edits_and_a_second_one_is(home):
    path = put(draft(home), "It ran — then stopped.\n\nThe end.\n")
    for old, new in (("The end.", "The last line."), ("It", "The run"), ("The end.", "The end.\n\nOne more line.")):
        assert_passes(run(home, "Edit", {"file_path": path, "old_string": old, "new_string": new}))
    for new in ("He ran — then stopped.", "It ran — then ended."):
        assert_denied(run(home, "Edit", {"file_path": path, "old_string": "The end.", "new_string": new}), "line 3: rule 13 ")
    edit = {"file_path": path, "old_string": "The end.", "new_string": "It is not just fast,\nbut also small."}
    assert_denied(run(home, "Edit", edit), "line 3: rule 9 ")


def case_an_edit_on_a_line_with_an_old_hit_is_judged_by_the_hits_it_adds(home):
    path = put(draft(home), "It ran — then stopped. The end.\n")
    edit = {"file_path": path, "old_string": "The end."}
    assert_passes(run(home, "Edit", {**edit, "new_string": "The test runner failed."}))
    code, out, err = run(home, "Edit", {**edit, "new_string": "The test harness failed."})
    spec = out["hookSpecificOutput"]
    assert (code, err) == (0, "") and "permissionDecision" not in spec, out
    assert "rule 26 " in spec["additionalContext"] and "rule 13 " not in spec["additionalContext"], out
    denied = run(home, "Edit", {**edit, "new_string": "The test harness → failed."})
    assert_denied(denied, "line 1: rule 33 ")
    assert "rule 13 " not in denied[1]["hookSpecificOutput"]["permissionDecisionReason"], denied


def case_a_long_run_of_emojis_does_not_let_a_denied_phrase_through(home):
    assert_denied(write(home, draft(home), SLOP + f"\nRating: {'⚠️' * 4000} read this.\n"), "line 1: rule 13 ")


def case_a_hit_that_forms_with_the_text_around_the_edit_is_the_edits(home):
    for text, old, new, rule in (
            ("We can use the cache.", "use", "leverage", 31), ("It ran, then stopped.", ",", " —", 13),
            ("It is fast, but also small.", "is fast", "is not just fast", 9),
            ("The step `a → b` ran.", "`a → b`", "a → b", 33), ("> a → b\n\nSo it ran.", "> a", "a", 33)):
        path = put(draft(home), text + "\n")
        assert_denied(run(home, "Edit", {"file_path": path, "old_string": old, "new_string": new}), f"line 1: rule {rule} ")


def case_an_edit_that_spans_an_old_hit_and_leaves_it_passes(home):
    path = put(draft(home), "It ran — then it stoped.\n")
    edit = {"file_path": path, "old_string": "It ran — then it stoped."}
    assert_passes(run(home, "Edit", {**edit, "new_string": "It ran — then it stopped."}))
    assert_denied(run(home, "Edit", {**edit, "new_string": "It ran — then it stopped — twice."}), "`stopped — twice")
    assert_denied(run(home, "Edit", {**edit, "new_string": "The run — it stopped."}), "`run — it`")


def case_an_edit_whose_old_string_is_not_literally_in_the_draft_is_judged_on_its_text(home):
    path = put(draft(home), "It’s the “first” run.\n\nIt’s the “first” run.\n")  # the Edit tool matches these quotes
    for replace_all in (False, True):
        edit = {"file_path": path, "old_string": 'It\'s the "first" run.', "replace_all": replace_all}
        assert_denied(run(home, "Edit", {**edit, "new_string": "First run → second."}), "line 1: rule 33 ")
        assert_passes(run(home, "Edit", {**edit, "new_string": "The second run."}))
    path = put(draft(home), "I hope “that” helps you.\n\n```\nIt’s here.\n```\n")
    assert_denied(run(home, "Edit", {"file_path": path, "old_string": '"that"', "new_string": "that"}), "rule 20 ")
    assert_passes(run(home, "Edit", {"file_path": path, "old_string": "It's here.", "new_string": "a → b"}))


def case_a_write_outside_the_root_is_never_linted(home):
    for path in ("notes.md", "workspace/shelf/pr-draft.md", "workspace/drafts-old/reply.md", "workspace/drafts.md",
                 "workspace/drafts/../shelf/reply.md", "elsewhere/workspace/drafts/reply.md"):
        assert_passes(write(home, os.path.join(home, path)))
    assert_passes(write(home, "drafts/reply.md", cwd=home))
    path = put(os.path.join(home, "notes.md"), "One.\n")
    assert_passes(run(home, "Edit", {"file_path": path, "old_string": "One.", "new_string": "One — two."}))


def case_the_ways_to_name_a_file_under_the_root(home):
    workspace = os.path.join(home, "workspace")
    assert_denied(write(home, "~/workspace/drafts/someone-shelf/reply.md"))
    assert_denied(write(home, "drafts/reply.md", cwd=workspace))
    assert_denied(write(home, os.path.join(workspace, "shelf", "..", "drafts", "reply.md")))
    assert_denied(write(home, os.path.join(workspace, "drafts", "reply.md")))


def case_symlinks_are_followed_for_the_root_and_the_file(home):
    kept, checkout = os.path.join(home, "kept"), os.path.join(home, "workspace", "shelf")
    os.makedirs(os.path.join(kept, "someone-shelf"))
    os.makedirs(checkout)
    os.symlink(kept, os.path.join(home, "workspace", "drafts"))
    os.symlink(os.path.join(kept, "someone-shelf"), os.path.join(checkout, "drafts"))
    os.symlink(checkout, os.path.join(kept, "shelf"))
    for path in (draft(home), os.path.join(kept, "reply.md"), os.path.join(checkout, "drafts", "reply.md")):
        assert_denied(write(home, path))
    assert_passes(write(home, os.path.join(kept, "shelf", "reply.md")))


def case_the_variable_moves_the_root(home):
    moved = os.path.join(home, "notes", "outgoing")
    for value in (moved, moved + "/", "~/notes/outgoing", "~/notes/x/../outgoing"):
        env = {"DK_DRAFTS_DIR": value}
        assert_denied(write(home, os.path.join(moved, "someone-shelf", "reply.md"), env=env))
        assert_passes(write(home, draft(home), env=env))
        assert_passes(write(home, moved + "-old/reply.md", env=env))
    assert_denied(write(home, draft(home), env={"DK_DRAFTS_DIR": ""}))
    assert_passes(write(home, os.path.join(home, "notes.md"), env={"DK_DRAFTS_DIR": ""}))
    assert_denied(write(home, draft(home), env={"DK_DRAFTS_DIR": "/"}))


def case_a_hint_passes_and_is_handed_on(home):
    code, out, err = write(home, draft(home), "The other surface.\n")
    spec = out["hookSpecificOutput"]
    assert (code, err) == (0, "") and "permissionDecision" not in spec, out
    assert "draft (reply.md), line 1: rule 26 " in spec["additionalContext"], out


def case_the_template_lines_of_another_owners_checkout_pass(home):
    checkout, config = os.path.join(home, "workspace", "shelf"), os.path.join(home, "gh")
    put(os.path.join(config, "hosts.yml"), "github.com:\n    user: acme\n")
    put(os.path.join(checkout, ".github", "PULL_REQUEST_TEMPLATE.md"), "## Before → after\n")
    git = ["git", "-C", checkout]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "remote", "add", "origin", "https://github.com/someone/shelf.git"], check=True)
    at = {"cwd": checkout, "env": {"GH_CONFIG_DIR": config}}
    assert_passes(write(home, draft(home), "## Before → after\n\nOne call.\n", **at))
    assert_denied(write(home, draft(home), "## Before → after\n\nTwo calls → one.\n", **at), "line 3: rule 33 ")
    path = put(draft(home), "Body.\n")
    edit = {"file_path": path, "old_string": "Body.", "new_string": "## Before → after"}
    assert_passes(run(home, "Edit", edit, **at))
    both = run(home, "Edit", {**edit, "new_string": "## Before → after\n\nTwo calls → one."}, **at)
    assert_denied(both, "line 3: rule 33 ")
    assert "line 1" not in both[1]["hookSpecificOutput"]["permissionDecisionReason"], both
    put(path, "```\nstep two\n```\nBody.\n")
    edit = {"file_path": path, "old_string": "step two\n```\nBody.", "new_string": "a → b\n```\n## Before → after"}
    assert_passes(run(home, "Edit", edit, **at))
    subprocess.run([*git, "remote", "set-url", "origin", "https://github.com/acme/shelf.git"], check=True)
    assert_denied(write(home, draft(home), "## Before → after\n", **at), "rule 33 ")


def case_a_crash_in_the_lint_lets_the_write_through(home):
    scripts = os.path.dirname(HOOK)
    broken = {"raises": "raise RuntimeError('broken on purpose')", "does not parse": "def lint(:",
              "exits": "import sys; sys.exit(3)", "is missing": None}
    path = put(draft(home), "One.\n")
    for module in ("unslop.py", "outgoing-text.py"):
        for name, text in broken.items():
            copy = os.path.join(home, f"{module}-{name}".replace(" ", "-"))
            shutil.copytree(scripts, copy, ignore=shutil.ignore_patterns("__pycache__"))
            os.remove(os.path.join(copy, module))
            if text is not None:
                put(os.path.join(copy, module), text + "\n")
            hook = os.path.join(copy, "draft-lint.py")
            assert_passes(write(home, path, hook=hook))
            assert_passes(run(home, "Edit", {"file_path": path, "old_string": "One.", "new_string": "One — two."},
                              hook=hook))


def case_an_unexpected_payload_passes(home):
    for raw in ("not json", "[]", "{}", '{"tool_input": null}', '{"tool_input": {"file_path": 3}}'):
        assert_passes(run(home, "Write", None, raw=raw))
    for tool_input in ({}, {"content": None}, {"content": 3}, {"new_string": None}):
        assert_passes(run(home, "Write", {"file_path": draft(home), **tool_input}))
    with open(put(draft(home), ""), "wb") as f:
        f.write(b"\xff\n")
    assert_passes(run(home, "Edit", {"file_path": draft(home), "old_string": "a", "new_string": "b"}))


def case_hooks_json_runs_it_on_write_and_edit(home):
    with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as f:
        groups = json.load(f)["hooks"]["PreToolUse"]
    found = [(g["matcher"], "onFailure" in h) for g in groups for h in g["hooks"] if "draft-lint.py" in h["command"]]
    assert found == [("Edit|Write", False)], found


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
