#!/usr/bin/env python3
"""Static checks on the dk:post-deploy-check skill's prose; the checks across skills are in tests/test_skills.py."""
import ast
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
DK, ROOT, errors, skills = lib.DK, lib.ROOT, lib.errors, lib.skills

text = skills["post-deploy-check"].read_text()
due_script = (DK / "skills/post-deploy-check/due").read_text()
baseline = (ROOT / "plugins/dk-guard/scripts/session-baseline.py").read_text()


def pattern(source, name):
    m = re.search(rf"^{name} = re\.compile\((.*?), re\.M\)$", source, re.M | re.S)
    return ast.literal_eval("(" + m.group(1) + ")") if m else None


# The due date's fixed form is read in three places: the skill's example, its `due` script, the session baseline (#227).
form = re.search(r"\*\*Fixed form\.\*\*.*?```md\n(.*?)\n```", text, re.S)
for name in ("DUE_LINE", "VERDICT"):
    if pattern(due_script, name) is None or pattern(due_script, name) != pattern(baseline, name):
        errors.append(f"skills/post-deploy-check: `due` and session-baseline.py read {name} differently")
if not form or not re.fullmatch(pattern(due_script, "DUE_LINE") or "^$", form.group(1), re.M):
    errors.append("skills/post-deploy-check: the **Fixed form** example is not a line `due` reads")
if not re.search(r"^## Post-deploy check: <verdict>$", text, re.M):
    errors.append("skills/post-deploy-check: the verdict comment no longer opens with the heading `due` reads")
# `due` and the baseline count only the five verdicts, so a progress report settles no date.
verdicts = re.findall(r"^\| \*\*([^*]+)\*\* \|", text, re.M)
named = re.search(r"\(\?:(.*?)\)", pattern(due_script, "VERDICT") or "")
if not named or sorted(named.group(1).split("|")) != sorted(verdicts) or len(verdicts) != 5:
    errors.append(f"skills/post-deploy-check: `due` reads verdicts {named and named.group(1)}, the table names {verdicts}")
if "`## Post-deploy check: progress report`, which settles no date" not in text:
    errors.append("skills/post-deploy-check: a progress report has no heading of its own")

# The schedule names the hosts that qualify and those that do not, and the comment says which path applies (#227).
schedule = text.partition("## Due date and schedule")[2]
for what, needle in (("T3 Code's scheduled tasks as qualifying", r"\*\*Qualifies:\*\* T3 Code's scheduled tasks"),
                     ("a one-off task at the due date", r'type: "once", runAt: "<the due date>"'),
                     ("CronCreate and cloud tasks as not qualifying", r"\*\*Does not qualify:\*\* Claude Code's `CronCreate`.*cloud scheduled tasks"),
                     ("the scheduled path's comment line", r"`Scheduled: a T3 Code task"),
                     ("the floor's comment line", r"`Not scheduled: .*session baseline")):
    if not re.search(needle, schedule):
        errors.append(f"skills/post-deploy-check: **Due date and schedule** does not name {what}")
if not re.search(r"\*\*Shipped but not exercised\*\*[^\n]*scheduled again", text):
    errors.append("skills/post-deploy-check: a Shipped-but-not-exercised verdict's new due date is not scheduled again")
if not re.search(r"Every other verdict that keeps the label \(\*\*Shipped but not exercised\*\*, \*\*Broken check\*\*, "
                 r"\*\*Waiting on the maintainer\*\*\) also sets a new due date, in its fixed form and scheduled again", text):
    errors.append("skills/post-deploy-check: a Broken check or Waiting verdict settles its date and sets no new one")
if not re.search(r"\*\*Scheduled run\.\*\*[^\n]*`verdict posted` or `not yet due`, it stops with nothing posted", text):
    errors.append("skills/post-deploy-check: a scheduled run does not stop when a verdict already settled its date")
after_merge = (DK / "skills/issue-flow/after-merge.md").read_text()
if "**Due date and schedule**" not in after_merge:
    errors.append("skills/issue-flow/after-merge.md: the labelling step does not point at the due date's form and schedule")

lib.finish("dk:post-deploy-check")
