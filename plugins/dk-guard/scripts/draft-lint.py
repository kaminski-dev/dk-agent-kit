#!/usr/bin/env python3
"""dk-guard PreToolUse hook: dk-unslop on a draft the maintainer sends by hand (#276).

A mail, a chat message or a comment the maintainer posts passes no tool, so no
hook on a command sees it. dk:issue-flow writes such a draft to a file under
the drafts folder, ~/workspace/drafts unless DK_DRAFTS_DIR names another, and
this hook lints it there: a Write's content, or the text an Edit puts in, that
breaks a deny rule is denied with the answer the other channels give
(outgoing-text.py), and the hints are handed on. Every other file is left
alone, and so is every write when the hook itself fails: it fails open.
"""
import json
import os
import sys

ROOT = os.path.join("~", "workspace", "drafts")


def resolved(path, cwd):
    """The file a path names: `~` expanded, relative to cwd, `..` taken out as the tools do, then symlinks followed."""
    return os.path.realpath(os.path.abspath(os.path.join(cwd, os.path.expanduser(path))))


def is_draft(path, cwd):
    root = resolved(os.environ.get("DK_DRAFTS_DIR") or ROOT, cwd)
    return os.path.commonpath([root, resolved(path, cwd)]) == root


def load(script):
    import importlib.util  # here, since most writes are no draft
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), script)
    spec = importlib.util.spec_from_file_location(script[:-3].replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def decide(data):
    """("deny" or "hint", the reason) for a hook payload, or None to let it through."""
    tool_input, cwd = data["tool_input"], data.get("cwd") or os.getcwd()
    path = tool_input["file_path"]
    if not is_draft(path, cwd):
        return None
    outgoing = load("outgoing-text.py")

    def template():
        """The template lines a draft for the session's checkout may repeat, asked for only when the text has a hit."""
        return load("guard-bash.py").foreign_template(cwd, outgoing)

    draft = f"draft ({os.path.basename(path)})"
    if "content" in tool_input:
        return outgoing.check([outgoing.Text(draft, tool_input["content"], False, template)])
    found = outgoing.check([outgoing.Text(f"text put into the {draft}", tool_input["new_string"], False, template)])
    if found and found[0] == "deny" and passes_in_place(outgoing, resolved(path, cwd), tool_input, template):
        return None
    return found


def passes_in_place(outgoing, path, edit, template):
    """Whether what an edit puts in passes where it stands, as inside a fenced block that its text alone does not show.
    The lines the draft holds already are skipped: they are not the edit's."""
    try:
        with open(path, encoding="utf-8") as f:
            before = f.read()
    except FileNotFoundError:
        return False
    if edit["old_string"] not in before:
        return False  # the Edit tool also matches straight quotes to curly ones, so the edit may still apply
    after = before.replace(edit["old_string"], edit["new_string"], -1 if edit.get("replace_all") else 1)
    found = outgoing.check([outgoing.Text("", after, False, lambda: before.splitlines() + template())])
    return not (found and found[0] == "deny")


def main():
    try:
        found = decide(json.load(sys.stdin))
    except (Exception, SystemExit):
        return
    if found:
        level, reason = found
        answer = {"permissionDecision": "deny", "permissionDecisionReason": "dk-guard: " + reason} if level == "deny" \
            else {"additionalContext": reason}
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **answer}}))


if __name__ == "__main__":
    main()
