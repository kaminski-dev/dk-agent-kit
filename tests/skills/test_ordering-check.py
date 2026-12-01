#!/usr/bin/env python3
"""Static checks on the dk:ordering-check skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
errors, frontmatter, skills = lib.errors, lib.frontmatter, lib.skills

# Other skills (dk:diagnosing-bugs, dk:triage) and the agent mid-work must reach it, so it is model-invoked, and its
# description, loaded every turn, stays narrow (#141).
skill = skills.get("ordering-check")
if skill is None:
    errors.append("skills/ordering-check: missing (#207)")
else:
    fm, text = frontmatter(skill), skill.read_text()
    if "disable-model-invocation" in fm:
        errors.append("skills/ordering-check: must be model-invoked (no disable-model-invocation)")
    if len(fm.get("description", "")) > 300:
        errors.append(f"skills/ordering-check: description is {len(fm.get('description', ''))} chars (> 300, #141)")
    if not re.search(r"<!-- Adapted from cursor/plugins pstack@[0-9a-f]+ skills/create-formal-verification-skill, "
                     r"skills/statechart, MIT", text):
        errors.append("skills/ordering-check: no `<!-- Adapted from cursor/plugins pstack@<commit> "
                      "skills/create-formal-verification-skill, skills/statechart, MIT` marker")
    for what, pattern in (
        # The jetztbar trial's model invented a path its replay could not reproduce (#141): a path counts only once a
        # test on the real code reproduces it, and one that does not is the explorer's mistake, named in the report.
        ("the replay rule: a path counts only once a test on the real code reproduces it, one step per explorer step",
         r"[Nn]o path is reported[^.]*until a replay test[^.]*real code[^.]*one test step per explorer step"),
        ("a path that does not reproduce counted as a mistake in the explorer, named in the report",
         r"does not reproduce is a mistake in the explorer[^.]*report says what was wrong"),
        # The same trial aged one row of two and missed a 60-second duplicate check (#141).
        ("the time rule: a time-passes step ages every timestamp the code compares, not only the rule's",
         r"[Tt]ime passes[^.]*ages every timestamp the code compares[^.]*not only the one in the rule"),
        ("the tool choice: the explorer when every actor is driven from one test process",
         r"bounded explorer[^.]*one test process"),
        # #210: the TLA+ branch checks the model and replays its paths like the explorer's, with tla.md as its step 3.
        ("the TLA+ branch taking step 3 from tla.md", r"picks a TLA\+ model[^.]*\[tla\.md\]\(tla\.md\)"),
        ("a model path replayed one test step per model action",
         r"[Nn]o path is reported[^.]*one test step per explorer step or model action"),
        ("a path that does not reproduce sending the run back to the explorer or the model",
         r"does not reproduce is a mistake in the explorer or the model[^.]*report says what was wrong"),
        ("the time rule applied to the model as well as the explorer and every replay",
         r"ages every timestamp the code compares[^.]*in the explorer or the model and in every replay"),
        ("a pass on a model caught breaking on a planted break in a copy of the model",
         r"copy of the model[^.]*TLC must report the rule broken"),
        ("no model, view, chart or TLC output left in the tree",
         r"model, its view, its chart and TLC's output[^.]*never in the tree"),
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
        # Two eval runs of #402 (#208) started at N 11 and 12 under a 900-second timeout and ran past the case's
        # 30 minutes; N rises one step at a time, each run under a two-minute timeout.
        # #210's real run: a fake that plays every Sendcloud answer made the rule pick the explorer, though the break
        # was 5 steps deep in a graph 24 deep; leases of minutes beside a 15-day watch made one "time passes" event
        # invent a path; and a replay test that skipped without its database read as a run.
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
    ):
        if not re.search(pattern, text):
            errors.append(f"skills/ordering-check: does not name {what}")
    if "checks nothing" in text:
        errors.append("skills/ordering-check: the TLA+ branch still checks nothing (#210)")

    # The TLA+ path's step 3, read only on that branch (#210).
    tla = skill.parent / "tla.md"
    tla_text = tla.read_text() if tla.is_file() else ""
    if not tla_text:
        errors.append("skills/ordering-check: no tla.md, the TLA+ path's step 3 (#210)")
    for what, pattern in (
        ("the toolchain's three lines exported one at a time, never through eval",
         r"`TLA2TOOLS`, `JAVA` and `STATECHART`[^.]*one at a time, never through `eval`"),
        ("each rule written as an INVARIANT", r"[Ee]ach rule an `INVARIANT`"),
        # The jetztbar trial's model left out a 60-second duplicate check (#141): every part points at code.
        ("true to the code: each action names its file:line and is one indivisible step in the code",
         r"\*\*True to the code\.\*\*[^.]*`file:line`[^.]*\. One action is one indivisible step in the code"),
        ("a model path that does not reproduce counted as the model's mistake, named in the report",
         r"does not reproduce, the model is wrong until shown otherwise[^.]*report says what was wrong"),
        # The trial's chart had 116 states and 297 arrows (#141): the view's labelling rules, adapted from statechart.
        ("state() labels by what the reader sees, never a variable name",
         r"`state\(vars\)`[^.]*what the reader sees[^.]*never a variable name"),
        ("step() labels as the reader sees it happen, conditions in brackets",
         r"`step\(action, from, to\)`[^.]*as the reader sees it happen[^\n]*in brackets"),
        ("coarsening to about 20 arrows, then hiding steps by statechart's rules",
         r"[Cc]oarsen to about 20 arrows[^\n]*`null`[^\n]*all the steps of an arrow or none"),
        ("the paths alone when the chart stays over about 20 arrows", r"paths alone"),
    ):
        if tla_text and not re.search(pattern, tla_text):
            errors.append(f"skills/ordering-check/tla.md: does not name {what}")

    # #141's report order: rule and harm, tool, bound, paths, replay output, what is left out.
    report = re.search(r"^## \d+\. Report.*?(?=^## |\Z)", text, re.M | re.S)
    order = ["**Rule**", "**Harm**", "**Tool**", "**Bound**", "**Paths**", "**Replay**", "**Left out**"]
    at = [report.group(0).find(item) if report else -1 for item in order]
    if -1 in at or at != sorted(at):
        errors.append(f"skills/ordering-check: the Report section does not list {', '.join(order)} in that order")

    # pstack is pinned, not vendored (#141): a branch or a short SHA would let an upstream change alter a run.
    setup = skill.parent / "tla-toolchain"
    if not setup.is_file() or not re.search(r"^PSTACK_COMMIT=[0-9a-f]{40}$", setup.read_text(), re.M):
        errors.append("skills/ordering-check: tla-toolchain does not name pstack by a full 40-character commit "
                      "(`PSTACK_COMMIT=<sha>`, #209)")

# The view's labelling rules are adapted from statechart's Pick the chart, so its UPSTREAM.md row says so (#210).
upstream = (lib.ROOT / "upstream" / "UPSTREAM.md").read_text()
row = re.search(r"^\| skills/ordering-check \|.*$", upstream, re.M)
if not row or "view's labelling rules" not in row.group(0) or "checks nothing" in row.group(0):
    errors.append("upstream/UPSTREAM.md: the skills/ordering-check row does not cover the view's labelling rules, "
                  "or still says the TLA+ branch checks nothing (#210)")

readme = (lib.ROOT / "README.md").read_text()
overview = re.search(r"^\| `plugins/dk` \|.*$", readme, re.M)
if not overview or "`ordering-check`" not in overview.group(0):
    errors.append("README.md: the plugins/dk row does not name `ordering-check`")
third_party = (lib.ROOT / "THIRD_PARTY" / "README.md").read_text()
pstack_row = re.search(r"^\| \[cursor/plugins: pstack\].*$", third_party, re.M)
if not pstack_row or "`ordering-check`" not in pstack_row.group(0):
    errors.append("THIRD_PARTY/README.md: the pstack row does not name `ordering-check`")

lib.finish("dk:ordering-check")
