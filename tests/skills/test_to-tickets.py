#!/usr/bin/env python3
"""Static checks on the dk:to-tickets skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
errors, skills = lib.errors, lib.skills

text = skills["to-tickets"].read_text()
step = re.search(r"^### 4\..*?(?=^### 5\.)", text, re.M | re.S)
if not step or not re.search(lib.UNSLOP + r"[^\n]*show[^\n]*publish", step.group(0)):
    errors.append("skills/to-tickets: step 4 must call `dk:unslop` on the tickets' text before it shows or publishes them")
# dk:triage's ready.py and dk:implement-spec's preflight.py read this line in the issue body.
template = re.search(r"<issue-template>\n(.*?)</issue-template>", text, re.S)
if not template or not re.search(r"^Blocked by: #<n>", template.group(1), re.M):
    errors.append("skills/to-tickets: the issue template must name the blockers on a `Blocked by: #<n>` line")

lib.finish("dk:to-tickets")
