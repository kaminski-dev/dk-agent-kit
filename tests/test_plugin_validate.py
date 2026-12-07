#!/usr/bin/env python3
"""Runs `claude plugin validate .` and fails on any warning but the one left in on purpose: the missing `version`,
at most once per plugin, left out so installs track commits."""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

plugins = len(json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())["plugins"])
try:
    out = subprocess.run(["claude", "plugin", "validate", "."], cwd=ROOT, capture_output=True, text=True)
except OSError as e:
    sys.exit(f"FAIL claude plugin validate: {e}")
text = out.stdout + out.stderr
# Its advice (after "ℹ Advice") does not change the verdict and is not counted.
warnings = [line.strip() for line in text.split("ℹ Advice")[0].splitlines() if line.strip().startswith("❯")]
other = [w for w in warnings if "version: No version specified" not in w]
problems = []
if out.returncode:
    problems.append(f"exit {out.returncode}")
if other:
    problems.append("a warning other than the missing version: " + " | ".join(other))
if len(warnings) > plugins:
    problems.append(f"{len(warnings)} warnings for {plugins} plugins")
if problems:
    print(text[-2000:])
    sys.exit("FAIL claude plugin validate: " + "; ".join(problems))
print(f"PASS claude plugin validate: {plugins} plugins, {len(warnings)} missing-version warnings and no other")
