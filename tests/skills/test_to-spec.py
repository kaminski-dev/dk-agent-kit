#!/usr/bin/env python3
"""Static checks on the dk:to-spec skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
errors, skills = lib.errors, lib.skills

step = re.search(r"^3\. Write the spec.*$", skills["to-spec"].read_text(), re.M)
if not step or not re.search(lib.UNSLOP + r"[^\n]*publish", step.group(0)):
    errors.append("skills/to-spec: step 3 must call `dk:unslop` on the spec before it publishes it")

lib.finish("dk:to-spec")
