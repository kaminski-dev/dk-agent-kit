#!/usr/bin/env python3
"""Static checks on the dk:retro skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
errors, skills = lib.errors, lib.skills

# The retro's correct step judges a test as the review does (pstack correct, e5136d8).
retro_test = re.search(r"^   \d\. \*\*Test\*\*.*$", skills["retro"].read_text(), re.M)
if not retro_test or not re.search(r"still passes when the behaviour it checks breaks.*fails when only the internals change",
                                   retro_test.group(0)):
    errors.append("skills/retro: the correct step's **Test** level does not ask for a test that fails when the behaviour "
                  "breaks and keeps passing when only the internals change")

# A scheduled retro checks the run record first, files its report as one needs-triage issue, and every run records
# itself where the session baseline reads it (#228).
text = skills["retro"].read_text()
scheduled = re.search(r"^## Scheduled run\n(.*?)^## ", text, re.S | re.M)
scheduled = scheduled.group(1) if scheduled else ""
for what, pattern in (("its prompt", r"`/dk:retro scheduled`"),
                      ("the due check that stops on exit 1", r"`dk-runs due retro`.*Exit 1 means it is not due: stop"),
                      ("a record it cannot read left as the run's last message",
                       r"Exit 2 means it cannot tell.*its error as your last message"),
                      ("a window that starts after the last report's UNTIL",
                       r"\*\*Window\*\*: from the day after the `<UNTIL>`"),
                      ("one needs-triage issue for the report", r"one issue labelled `needs-triage`"),
                      ("the rule-to-check table in that issue", r"rule-to-check table"),
                      ("a run that ends with no question open", r"no question open")):
    if not re.search(pattern, scheduled, re.S):
        errors.append(f"skills/retro: its **Scheduled run** section does not name {what}")
if not re.search(r"^7\. Record the run.*`dk-runs record retro filed --ref <issue URL>`.*`dk-runs record retro reported`", text, re.M):
    errors.append("skills/retro: no last step records the run with dk-runs")

lib.finish("dk:retro")
