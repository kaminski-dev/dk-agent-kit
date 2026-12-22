#!/usr/bin/env python3
"""Checks what a Bash guard call for a plain allowed command pays at start-up (#197).

Every Bash call starts the guard, so its import is on every call's path: a call whose command no rule matches
imports neither `dataclasses` nor `subprocess`, compiles no regular expression at import (MAX_AT_IMPORT) and at
most MAX_IN_CALL in the whole call; a call that sends no text to other people loads no script beside the guard, the
unslop lint among them (#274); and every pattern still compiles, since a bad one now fails only where it is
first used. Each command runs in a fresh interpreter, started as guard-bash-cached.py starts
the guard, with the guard's standard-library imports loaded before counting so only the guard's own patterns count.
`python3 -I tests/hooks/test_guard_start.py <guard-bash.py>` checks another copy of the guard.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "..", "..", "plugins", "dk-guard", "scripts", "guard-bash.py")
MAX_AT_IMPORT, MAX_IN_CALL = 0, 15
SLOW_IMPORTS = ("dataclasses", "subprocess")
COMMANDS = ["ls -la", "cat README.md | head -20", "npm test 2>&1 | tail -5", "python3 -I tests/run.py origin/main",
            "rg -n 'def main' plugins"]
# git, gh and dk-comment-edit calls without a text; their repo flags cost patterns of their own, so only what they load counts
TEXTLESS = ["git status -sb", "git log --oneline -5 | head -3", "gh pr view 12 --json title", "gh issue list --label spec",
            "gh api repos/acme/remarks/pulls/5 --jq .title", "gh issue edit 12 --add-label spec", "git commit --amend --no-edit",
            "git rebase origin/main", "dk-comment-edit --help"]

PROBE = r"""
import importlib.util, io, json, re, sys
import collections, itertools, os, shlex  # the guard's own imports, loaded before counting
compiler = getattr(re, "_compiler", None) or __import__("sre_compile")
count, compile_ = [0], compiler.compile
def counting(*args, **kwargs):
    count[0] += 1
    return compile_(*args, **kwargs)
compiler.compile = counting
before = set(sys.modules)
spec = importlib.util.spec_from_file_location("guard_bash", sys.argv[1])
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
at_import, loaded, locate = count[0], [], importlib.util.spec_from_file_location
importlib.util.spec_from_file_location = lambda name, *args: loaded.append(name) or locate(name, *args)
sys.stdin, out, sys.stdout = io.StringIO(sys.argv[2]), sys.stdout, io.StringIO()
guard.main()
answer, sys.stdout = sys.stdout.getvalue(), out
print(json.dumps({"import": at_import, "call": count[0], "answer": answer, "loaded": loaded,
                  "imported": sorted(set(sys.modules) - before)}))
"""


def probe(guard, cmd):
    payload = json.dumps({"session_id": "test", "cwd": os.getcwd(), "hook_event_name": "PreToolUse",
                          "tool_name": "Bash", "tool_input": {"command": cmd}})
    out = subprocess.run([sys.executable, "-I", "-c", PROBE, guard, payload], capture_output=True, text=True)
    if out.returncode != 0:
        return None, out.stderr.strip()
    return json.loads(out.stdout), ""


def uncompilable(guard):
    """The guard's lazily compiled patterns that fail to compile, as `name: error`."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("guard_bash", guard)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    lazy = getattr(module, "LazyPattern", None)
    patterns = [(name, value) for name, value in vars(module).items() if lazy and isinstance(value, lazy)]
    patterns += [(f"{name}[{k}]", p) for name, value in vars(module).items() if isinstance(value, list)
                 for k, p in enumerate(value) if lazy and isinstance(p, lazy)]
    bad = []
    for name, pattern in patterns:
        try:
            pattern.match("")
        except Exception as e:
            bad.append(f"{name}: {e}")
    return bad, len(patterns)


def main():
    guard = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else GUARD)
    bad, total = uncompilable(guard)
    print(f"{'FAIL' if bad else 'ok  '} {total} patterns compile" + "".join(f"\n       {b}" for b in bad))
    failed = bool(bad)
    for cmd in COMMANDS:
        got, error = probe(guard, cmd)
        problems = [error] if got is None else (
            ["not allowed: " + got["answer"]] * bool(got["answer"])
            + [f"imports {m}" for m in SLOW_IMPORTS if m in got["imported"]]
            + [f"compiles {got['import']} patterns at import, more than {MAX_AT_IMPORT}"]
            * (got["import"] > MAX_AT_IMPORT)
            + [f"compiles {got['call']} patterns in the call, more than {MAX_IN_CALL}"] * (got["call"] > MAX_IN_CALL))
        problems += [f"loads {name}" for name in (got or {}).get("loaded", ())]
        failed += bool(problems)
        detail = f"{got['import']} patterns at import, {got['call']} in the call" if got else ""
        print(f"{'FAIL' if problems else 'ok  '} {cmd}: {'; '.join(problems) or detail}")
    for cmd, loads in [(cmd, []) for cmd in TEXTLESS] + [("git commit -m 'Fix x'", ["outgoing_text", "unslop"])]:
        got, error = probe(guard, cmd)
        ok = got is not None and got["loaded"] == loads and not got["answer"]
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {cmd}: loads {', '.join(loads) or 'nothing'}" + ("" if ok else f", got {got or error}"))
    total = len(COMMANDS) + len(TEXTLESS) + 2
    print(f"\n{total - failed}/{total} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
