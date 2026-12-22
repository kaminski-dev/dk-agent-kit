#!/usr/bin/env python3
"""Static checks on the dk:research skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
errors, skills = lib.errors, lib.skills

# The background agent writes the findings, so the line stands in its job (#270).
job = re.search(r"^Its job:\n.*", skills["research"].read_text(), re.M | re.S)
if not job or not re.search(lib.UNSLOP, job.group(0)):
    errors.append("skills/research: the agent's job must call `dk:unslop` on the findings before it saves them")

lib.finish("dk:research")
