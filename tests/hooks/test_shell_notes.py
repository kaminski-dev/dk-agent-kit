#!/usr/bin/env python3
"""shell-notes: a session and a subagent start with the notes, and the guard allows every command they recommend."""
import json
import os
import re
import subprocess
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from _lib import check, finish

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(HERE, "..", "..", "plugins", "dk-guard")
SCRIPTS = os.path.join(PLUGIN, "scripts")


def start(script, data, shell="/usr/bin/zsh"):
    r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, script)], input=data, capture_output=True, text=True,
                       env={**os.environ, "SHELL": shell})
    return r.returncode, r.stdout


def notes(event, shell="/usr/bin/zsh"):
    code, out = start("shell-notes.py", json.dumps({"hook_event_name": event}), shell)
    got = json.loads(out)["hookSpecificOutput"] if code == 0 and out.strip() else {}
    return got.get("additionalContext", "") if got.get("hookEventName") == event else ""


def decision(command):
    out = start("guard-bash.py", json.dumps({"tool_name": "Bash", "cwd": "/", "tool_input": {"command": command}}))[1]
    return json.loads(out)["hookSpecificOutput"].get("permissionDecision", "hint") if out.strip() else "allow"


hooks = json.load(open(os.path.join(PLUGIN, "hooks", "hooks.json")))["hooks"]
for event in ("SessionStart", "SubagentStart"):
    check(f"{event} runs the hook", any("shell-notes.py" in h["command"] for g in hooks[event] for h in g["hooks"]))
    check(f"{event} gets the notes", "dk-guard" in notes(event))
check("only a main session gets the note on commands for the user",
      "hand the user" in notes("SessionStart") and "hand the user" not in notes("SubagentStart"))
check("another event gets none", notes("PreToolUse") == "")
check("input that is no JSON prints nothing and exits 0", start("shell-notes.py", "no json") == (0, ""))
check("bash gets no zsh note", "zsh" not in notes("SessionStart", "/bin/bash") and "zsh" in notes("SessionStart"))

commands = [c.replace("<N>", "12").replace("<PR>", "12").replace("…", "echo $x").replace("(cmd)", "(git log)")
            for c in re.findall(r"`([^`]+)`", notes("SessionStart")) if " " in c and "$cmd" not in c]
check("the notes quote commands", len(commands) >= 6, commands)
for command in commands:
    check(f"the guard allows {command}", decision(command) in ("allow", "hint"), decision(command))
for command, phrase in {"gh issue view 12 --comments": "--json title,body", "git show $rev:refs/x": "Brace a variable",
                        "g='git -C /x'; $g log": "as a function", "cat": "Give every `cat`",
                        "gh pr checks 12 --watch": "background", "rm -r /tmp/353/verify.Ab12Cd/change": "discarded"}.items():
    check(f"the guard denies {command!r} and the notes name the way out",
          decision(command) == "deny" and phrase in notes("SessionStart"), decision(command))
finish()
