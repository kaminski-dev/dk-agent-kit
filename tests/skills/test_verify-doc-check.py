#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import ROOT, errors, finish, part, section, skills

text = skills["verify-doc-check"].read_text()
dk_runs = (ROOT / "plugins/dk-guard/bin/dk-runs").read_text()

# Every run records its outcome where the session baseline reads it; a scheduled run checks the record first (#228).
outcomes = re.findall(r"^- \*\*([a-z]+)\*\*:", text.partition("## Outcome")[2].partition("## ")[0], re.M)
if outcomes != ["clean", "changed", "blocked"]:
    errors.append(f"skills/verify-doc-check: the outcomes are {outcomes}, not clean, changed and blocked")
if "`dk-runs record verify-doc-check <clean|changed|blocked>`" not in text:
    errors.append("skills/verify-doc-check: a run does not record its outcome with dk-runs")
days = part(r"^DUE_DAYS = (\d+)$", dk_runs, re.M, 1)
if f"once its last run is {days} calendar days old" not in (ROOT / "README.md").read_text().replace("\n", " "):
    errors.append(f"README.md: the monthly runs are not due after the {days} days dk-runs counts")
if not re.search(r"`/dk:verify-doc-check scheduled`.*`dk-runs due verify-doc-check`.*exit 1 means it is not due.*"
                 r"exit 2 means it cannot tell.*error as its last message",
                 section(text, "Scheduled run"), re.S):
    errors.append("skills/verify-doc-check: its **Scheduled run** section does not check dk-runs due first")

# The suites are a fact of the doc, so the check reads that section and runs what it names (#249).
for step, pattern in (("2. Source wave", r"Split the doc by its sections \([^)]*\bsuites\b"),
                      ("3. Live pass", r"^- each suite the doc names runs")):
    if not re.search(pattern, text.partition(f"## {step}")[2].partition("\n## ")[0], re.M):
        errors.append(f"skills/verify-doc-check: step {step} leaves out the doc's suites")

finish("dk:verify-doc-check")
