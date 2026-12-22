#!/usr/bin/env python3
"""Runs dk-guard's check of outgoing texts where it can fail: check() of outgoing-text.py as a hook calls it, and both
hooks as processes in copies of the plugin's scripts whose lint is broken on purpose, which must let the call through while
the guard's other rules still deny (#274)."""
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent.parent / "plugins" / "dk-guard" / "scripts"
SLOP = "It ran — then stopped."
sys.dont_write_bytecode = True
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def load(path):
    spec = importlib.util.spec_from_file_location("outgoing_text", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hook(scripts, script, tool, tool_input):
    """The hook's exit code, its decision or `hint` or None, and the seconds it took."""
    start = time.monotonic()
    out = subprocess.run([sys.executable, "-I", scripts / script], capture_output=True, text=True, timeout=30,
                         input=json.dumps({"cwd": str(scripts), "tool_name": tool, "tool_input": tool_input}),
                         env={"PATH": os.environ["PATH"], "GH_CONFIG_DIR": os.devnull})
    spec = json.loads(out.stdout)["hookSpecificOutput"] if out.stdout.strip() else {}
    return out.returncode, spec.get("permissionDecision") or ("hint" if spec else None), time.monotonic() - start


def bash(scripts, command):
    return hook(scripts, "guard-bash-cached.py", "Bash", {"command": command})


outgoing = load(SCRIPTS / "outgoing-text.py")
Text = outgoing.Text
level, reason = outgoing.check([Text("draft (reply.md)", f"Hello.\n\n{SLOP}\n")])
check("a denial names the text, the line, the rule and the phrase, and the skill",
      level == "deny" and all(x in reason for x in ("dk:unslop", "- draft (reply.md), line 3: rule 13 (", "`ran — then`",
                                                    "block quote")) and "call of its own" not in reason, reason)
level, reason = outgoing.check([Text("a", "x\n" + "\n".join(f"a{n} → b" for n in range(4))), Text("b", "One.\n" + SLOP, True),
                                Text("c", SLOP)])
check("five hits over all texts, then a count of the rest", level == "deny" and reason.count(": rule ") == 5
      and "- b, line 2: rule 13" in reason and "- and 1 more" in reason and "- c" not in reason, reason)
check("a file read before the call runs is to be edited in a call of its own", "in a call of its own" in reason, reason)
got = outgoing.check([Text("a", "The other surface.")])
check("only hints: a hint", got and got[0] == "hint" and "rule 26" in got[1], got)
check("a clean text, none, an unreadable one and one that did not decode",
      [outgoing.check(t) for t in ([Text("a", "Fine.")], [], [Text("a", None), Text("a", "")], [Text("a", SLOP + "\ufffd")])]
      == [None] * 4)
asked = []
got = outgoing.check([Text("a", "Fine.", False, lambda: asked.append(1)), Text("a", SLOP, False, lambda: [SLOP])])
check("a template's lines pass, and are asked for only when the text has a hit", got is None and not asked, (got, asked))
check("a template that cannot be read lets the text through",
      outgoing.check([Text("a", SLOP, False, lambda: 1 / 0)]) is None)

check("no alarm outlives a check", outgoing.signal.getitimer(outgoing.signal.ITIMER_REAL) == (0, 0))
outgoing.SECONDS = 0.3
start = time.monotonic()


def slow():
    while True:
        try:
            time.sleep(5)
        except Exception:  # an error handler inside the lint must not outlive the limit
            pass


got = outgoing.check([Text("a", SLOP, False, slow)])
took = time.monotonic() - start
check("the check stops at its time limit", got is None and took < 2, (got, took))

with tempfile.TemporaryDirectory(prefix="dk-outgoing-") as tmp:
    root = pathlib.Path(tmp)
    form = root / "repo" / ".github" / "ISSUE_TEMPLATE"
    form.mkdir(parents=True)
    (form / "bug.yaml").write_text(
        "body:\n  - type: checkboxes\n    attributes:\n      label: 'It''s new'\n      options:\n        - label: >-\n"
        "            I searched —\n            it is new\n          required: true\n        - label: \"A \\u2192 B\"\n")
    (root / "repo" / "docs").mkdir()
    (root / "repo" / "docs" / "pull_request_template.md").write_text("## A → B\n")
    (root / "repo" / "README.md").write_text("Not a template → no.\n")
    lines = outgoing.template_lines(str(root / "repo"))
    check("a form's labels as GitHub writes them, a folded and an escaped one too, and a template in docs/",
          {"### It's new", "- [ ] I searched — it is new", "- [ ] A → B", "## A → B"} <= set(lines), lines)
    check("no other file of the repo", not any("Not a template" in line for line in lines), lines)
    check("a repo without templates", outgoing.template_lines(str(form / "none")) == [])

    BROKEN = {
        "raises": "raise RuntimeError('broken on purpose')",
        "does not parse": "def lint(:",
        "exits": "import sys; sys.exit(3)",
        "raises in lint()": "RULES = []\ndef lint(*_, **__): raise KeyError('broken on purpose')",
        "returns nonsense": "RULES = []\ndef lint(*_, **__): return [1]",
        "never ends": "RULES = []\ndef lint(*_, **__):\n    while True: pass",
        "is missing": None,
    }
    for script in ("unslop.py", "outgoing-text.py"):
        for name, text in BROKEN.items():
            scripts = root / f"{script}-{name}".replace(" ", "-")
            shutil.copytree(SCRIPTS, scripts, ignore=shutil.ignore_patterns("__pycache__"))
            module = scripts / "outgoing-text.py"
            module.write_text(module.read_text().replace("SECONDS = 5 ", "SECONDS = 1 "))
            if script == "outgoing-text.py" and name == "never ends":
                continue  # its own code is what ends a lint; a loop in it would run into the hook's timeout
            (scripts / script).unlink()
            if text is not None:
                (scripts / script).write_text(text + "\n")
            if script == "unslop.py":
                got = load(module).check([Text("a", SLOP)])
                check(f"{script} {name}: check() gives no finding", got is None, got)
            got = bash(scripts, f"git commit -m '{SLOP}'")
            check(f"{script} {name}: the commit goes through", got[:2] == (0, None) and got[2] < 5, got)
            if name in ("raises", "never ends"):
                got = bash(scripts, f"git commit -m '{SLOP}'; docker system prune -af")
                check(f"{script} {name}: another rule still denies", got[:2] == (0, "deny"), got)
                got = hook(scripts, "pr-attribution.py", "mcp__t3-code__comment_on_issue", {"body": SLOP})
                check(f"{script} {name}: the host tool's comment goes through", got[:2] == (0, None), got)
    got = bash(SCRIPTS, f"git commit -m '{SLOP}'")
    check("the same commit with the lint as it ships is denied", got[:2] == (0, "deny"), got)

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
