#!/usr/bin/env python3
"""Static checks on the dk:verify-doc-check skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
ROOT, errors, skills = lib.ROOT, lib.errors, lib.skills

text = skills["verify-doc-check"].read_text()
dk_runs = (ROOT / "plugins/dk-guard/bin/dk-runs").read_text()

# Every run records its outcome where the session baseline reads it; a scheduled run checks the record first (#228).
outcomes = re.findall(r"^- \*\*([a-z]+)\*\*:", text.partition("## Outcome")[2].partition("## ")[0], re.M)
if outcomes != ["clean", "changed", "blocked"]:
    errors.append(f"skills/verify-doc-check: the outcomes are {outcomes}, not clean, changed and blocked")
if "`dk-runs record verify-doc-check <clean|changed|blocked>`" not in text:
    errors.append("skills/verify-doc-check: a run does not record its outcome with dk-runs")
if not re.search(r'^SKILLS = \("retro", "verify-doc-check"\)$', dk_runs, re.M) or \
        not re.search(r"^DUE_DAYS = 28$", dk_runs, re.M) or "once its last run is 28 calendar days old" not in \
        (ROOT / "README.md").read_text().replace("\n", " "):
    errors.append("dk-runs: its skills or its 28 days no longer match the README")
scheduled = re.search(r"^## Scheduled run\n(.*?)^## ", text, re.S | re.M)
if not scheduled or not re.search(r"`/dk:verify-doc-check scheduled`.*`dk-runs due verify-doc-check`.*exit 1 means it is not due.*exit 2 means it cannot tell.*"
                                  r"error as its last message",
                                  scheduled.group(1), re.S):
    errors.append("skills/verify-doc-check: its **Scheduled run** section does not check dk-runs due first")

# The suites and the history data are facts of the doc, so the check reads those sections and runs what they name
# (#249, #251).
for fact, step, pattern in (
    ("suites", "2. Source wave", r"Split the doc by its sections \([^)]*\bsuites\b"),
    ("suites", "3. Live pass", r"^- each suite the doc names runs"),
    ("history data", "2. Source wave", r"Split the doc by its sections \([^)]*\bhistory data\b"),
    ("history data", "3. Live pass", r"^- the history data loads"),
):
    if not re.search(pattern, text.partition(f"## {step}")[2].partition("\n## ")[0], re.M):
        errors.append(f"skills/verify-doc-check: step {step} leaves out the doc's {fact}")

lib.finish("dk:verify-doc-check")
