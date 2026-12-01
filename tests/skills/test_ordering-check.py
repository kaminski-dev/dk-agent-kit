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
        ("the TLA+ branch reporting its choice and checking nothing",
         r"picks a TLA\+ model[^.]*checks nothing"),
        ("a pass only after a planted break was caught in a throwaway worktree",
         r"pass is reported only after[^.]*planted break[^.]*throwaway worktree"),
        ("the explorer removed, one plain replay test per broken path left",
         r"explorer is deleted[^.]*one plain replay test per broken path"),
        # Two eval runs of #402 (#208) started at N 11 and 12 under a 900-second timeout and ran past the case's
        # 30 minutes; N rises one step at a time, each run under a two-minute timeout.
        ("N raised one at a time, each explorer run under `timeout 120`",
         r"raise it by one[^.]*`timeout 120`"),
        ("the never-commit rule", r"never commits or pushes"),
        ("filing outside an issue as bug plus needs-triage", r"`bug` and `needs-triage`"),
        ("the report posted per dk:issue-flow's Comments", r"`dk:issue-flow`'s \*\*Comments\.\*\*"),
    ):
        if not re.search(pattern, text):
            errors.append(f"skills/ordering-check: does not name {what}")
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

readme = (lib.ROOT / "README.md").read_text()
overview = re.search(r"^\| `plugins/dk` \|.*$", readme, re.M)
if not overview or "`ordering-check`" not in overview.group(0):
    errors.append("README.md: the plugins/dk row does not name `ordering-check`")
third_party = (lib.ROOT / "THIRD_PARTY" / "README.md").read_text()
pstack_row = re.search(r"^\| \[cursor/plugins: pstack\].*$", third_party, re.M)
if not pstack_row or "`ordering-check`" not in pstack_row.group(0):
    errors.append("THIRD_PARTY/README.md: the pstack row does not name `ordering-check`")

lib.finish("dk:ordering-check")
