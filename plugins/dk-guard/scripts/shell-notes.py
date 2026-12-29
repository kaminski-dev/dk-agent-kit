#!/usr/bin/env python3
"""dk-guard SessionStart and SubagentStart hook: the command shapes the Bash guard denies most, told before the first call.

A denial costs the whole call, and most came in a session's or subagent's first calls, before any skill was loaded:
854 of the 1,047 denials of 2026-12-22 to 12-29 were for one of these shapes. A subagent sees no SessionStart output,
so the hook answers SubagentStart too. evals/fleet replays the shapes; a line here earns its place there.
Any error prints nothing (fails open).
"""
import json
import os
import sys

NOTES = """Shell notes from dk-guard, which denies a whole call for one wrong part:
- Read an issue with `gh issue view <N> --json title,body,labels,comments`. Piped, `--comments` leaves out the body.
- Keep earlier output in a `verify.XXXXXX` run directory: before a rerun, `mkdir -p discarded` there and `mv` the old files in.
- See where a PR stands with `pr-wait <PR> --once` or `gh pr checks <PR>`; a wait for CI or a merge runs in the background.
- Give every `cat` a file or a here-doc.
- Put a removal in a call of its own, with each path written out literally. Fresh `mktemp -d` directories need none."""
ZSH = """
- This shell is zsh. Brace a variable before a colon: `git show "${rev}:$file"`, `"${image}:latest"`.
- zsh runs `$cmd` as one word. Name a repeated command as a function: `other() { git -C /path "$@"; }`, then `other log`.
- Split lines with `while IFS= read -r x; do …; done < <(cmd)`."""

# Only a main session talks to the user.
USER = """
- Before you hand the user a command, check from here that it can work as pasted: may that account use sudo (`sudo -n -l`), \
is the tool on that account's PATH, is every value filled in."""


def main():
    try:
        event = json.load(sys.stdin).get("hook_event_name")
        notes = NOTES + (ZSH if os.path.basename(os.environ.get("SHELL", "")) == "zsh" else "")
        notes += USER if event == "SessionStart" else ""
        if event in ("SessionStart", "SubagentStart"):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": notes}}))
    except Exception:
        pass


if __name__ == "__main__":
    main()
