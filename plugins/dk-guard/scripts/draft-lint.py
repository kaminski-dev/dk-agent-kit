#!/usr/bin/env python3
"""dk-guard PreToolUse hook: dk-unslop on a draft the maintainer sends by hand (#276).

A mail, a chat message or a comment the maintainer posts passes no tool, so no
hook on a command sees it. dk:issue-flow writes such a draft to a file under
the drafts folder, ~/workspace/drafts unless DK_DRAFTS_DIR names another, and
this hook lints it there: a Write's content, or the draft as an Edit leaves it
without the hits the Edit did not cause. A text that breaks a deny rule is denied with
the answer the other channels give (outgoing-text.py), and the hints are handed
on. Every other file is left alone, and so is every write when the hook itself
fails: it fails open.
"""
import collections
import json
import os
import re
import sys

ROOT = os.path.join("~", "workspace", "drafts")
STRAIGHT = str.maketrans("\u201c\u201d\u2018\u2019", "\"\"''")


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
    before, old, new = read(resolved(path, cwd)), tool_input["old_string"], tool_input["new_string"]
    places = found_at(before, old) or found_at(before.translate(STRAIGHT), old.translate(STRAIGHT))
    if not places:
        return outgoing.check([outgoing.Text(f"text put into the {draft}", new, False, template)])

    after = before
    for start in reversed(places if tool_input.get("replace_all") else places[:1]):
        after = after[:start] + new + after[start + len(old):]

    def not_the_edits():
        """The template's lines, and those whose hits the draft had as often before the edit. A hit is known by its rule
        and its phrase, so one whose phrase the edit rewords is the edit's."""
        lint = load("unslop.py").lint
        had, has = (collections.Counter((hit.rule, hit.phrase) for hit in lint(text)) for text in (before, after))
        lines, added = after.split("\n"), has - had
        of_edit = {lines[hit.line - 1] for hit in lint(after) if (hit.rule, hit.phrase) in added}
        return template() + [lines[hit.line - 1] for hit in lint(after) if lines[hit.line - 1] not in of_edit]

    return outgoing.check([outgoing.Text(draft, after, False, not_the_edits)])


def found_at(text, old):
    return [m.start() for m in re.finditer(re.escape(old), text)]


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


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
