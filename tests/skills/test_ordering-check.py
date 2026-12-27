#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import errors, finish, frontmatter, names, section, skills

# Other skills (dk:diagnosing-bugs, dk:triage) and the agent mid-work must reach it, so it is model-invoked, and its
# description, loaded every turn, stays narrow (#141).
skill = skills["ordering-check"]
fm, text = frontmatter(skill), skill.read_text()
if len(fm.get("description", "")) > 300:
    errors.append(f"skills/ordering-check: description is {len(fm.get('description', ''))} chars (> 300, #141)")
names("skills/ordering-check: does not name", text, (
    # The jetztbar trial's model invented a path its replay could not reproduce (#141): a path counts only once a
    # test on the real code reproduces it, and one that does not is the explorer's mistake, named in the report.
    ("the replay rule: a path counts only once a test on the real code reproduces it, one step per explorer step or model action",
     r"[Nn]o path is reported[^.]*until a replay test[^.]*real code[^.]*one test step per explorer step or model action"),
    # The same trial aged one row of two and missed a 60-second duplicate check (#141).
    ("the time rule: a time-passes step ages every timestamp the code compares, not only the rule's",
     r"[Tt]ime passes[^.]*ages every timestamp the code compares[^.]*not only the one in the rule"),
    ("the tool choice: the explorer when every actor is driven from one test process",
     r"bounded explorer[^.]*one test process"),
    ("the TLA+ branch taking step 3 from tla.md", r"picks a TLA\+ model[^.]*\[tla\.md\]\(tla\.md\)"),
    ("a path that does not reproduce sending the run back to the explorer or the model",
     r"does not reproduce is a mistake in the explorer or the model[^.]*report says what was wrong"),
    ("the time rule applied to the model as well as the explorer and every replay",
     r"ages every timestamp the code compares[^.]*in the explorer or the model and in every replay"),
    ("a pass on a model caught breaking on a planted break in a copy of the model",
     r"copy of the model[^.]*TLC must report the rule broken"),
    ("the report's Tool item saying an explorer or a model was used, and why",
     r"\*\*Tool\*\*: the bounded explorer or a TLA\+ model, and why"),
    ("a model's result as pstack's report: shortest path per broken rule, rules that hold, rules not checked",
     r"shortest path per broken rule[^.]*rules that hold[^.]*rules not checked"),
    ("a chart only when it keeps to dk:pr's diagram rules, the paths alone otherwise",
     r"chart goes in only when it keeps to `dk:pr`'s diagram rules[^.]*paths alone"),
    ("a pass only after a planted break was caught in a throwaway worktree",
     r"pass is reported only after[^.]*planted break[^.]*throwaway worktree"),
    ("the explorer removed, one plain replay test per broken path left",
     r"explorer is deleted[^.]*one plain replay test per broken path"),
    # Pins from #208's and #210's eval runs.
    ("size as a reason for a model: a break deeper than the explorer reaches in its timeout",
     r"TLA\+ model[^.]*also fits[^.]*more steps than the explorer reaches"),
    ("one time-passes event per clock scale, never while a shorter operation runs",
     r"one \"time passes\" event per scale[^.]*never while an operation shorter than that scale"),
    ("a skipped replay test counted as no run", r"skipped test is not a run"),
    ("N raised one at a time, each explorer run under `timeout 120`",
     r"raise it by one[^.]*`timeout 120`"),
    ("the never-commit rule", r"never commits or pushes"),
    ("filing outside an issue as bug plus needs-triage", r"`bug` and `needs-triage`"),
    ("the report posted per dk:issue-flow's Comments", r"`dk:issue-flow`'s \*\*Comments\.\*\*"),
))
names("skills/ordering-check/tla.md: does not name", (skill.parent / "tla.md").read_text(), (
    ("the toolchain's three lines exported one at a time, never through eval",
     r"`TLA2TOOLS`, `JAVA` and `STATECHART`[^.]*one at a time, never through `eval`"),
    ("each rule written as an INVARIANT", r"[Ee]ach rule an `INVARIANT`"),
    # The jetztbar trial's model left out a 60-second duplicate check (#141): every part points at code.
    ("true to the code: one action per step-1 event, naming its file:line",
     r"\*\*True to the code\.\*\* One action per step-1 event[^.]*`file:line`"),
    # The trial's chart had 116 states and 297 arrows (#141): the view's labelling rules, adapted from statechart.
    ("state() labels by what the reader sees, never a variable name",
     r"`state\(vars\)`[^.]*what the reader sees[^.]*never a variable name"),
    ("step() labels as the reader sees it happen, conditions in brackets",
     r"`step\(action, from, to\)`[^.]*as the reader sees it happen[^\n]*in brackets"),
    ("coarsening to about 20 arrows, then hiding steps by statechart's rules",
     r"[Cc]oarsen to about 20 arrows[^\n]*`null`[^\n]*all the steps of an arrow or none"),
    ("the paths alone when the chart stays over about 20 arrows", r"paths alone"),
))

report = section(text, r"\d+\. Report[^\n]*")
order = ["**Rule**", "**Harm**", "**Tool**", "**Bound**", "**Paths**", "**Replay**", "**Left out**"]
at = [report.find(item) for item in order]
if -1 in at or at != sorted(at):
    errors.append(f"skills/ordering-check: the Report section does not list {', '.join(order)} in that order")

finish("dk:ordering-check")
