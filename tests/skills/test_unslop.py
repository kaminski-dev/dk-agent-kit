#!/usr/bin/env python3
"""Static checks on the dk:unslop skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
errors, skills = lib.errors, lib.skills

text = skills["unslop"].read_text() if "unslop" in skills else ""
if not text:
    errors.append("skills/unslop: missing")
# Upstream's rule numbers are stable ids that a denial, a skill and the maintainer cite, gaps included (#270).
RULES = [3, 5, *range(7, 21), *range(22, 34)]
numbers = [int(n) for n in re.findall(r"^(\d+)\. ", text, re.M)]
if numbers != RULES:
    errors.append(f"skills/unslop: its rule numbers are {numbers}, not upstream's {RULES}")
if re.search(r"^disable-model-invocation:", text, re.M):
    errors.append("skills/unslop: has a disable-model-invocation line, so no other skill can call it")
if not re.search(r"<!-- Adapted from cursor/plugins pstack@2f87c85 skills/unslop, MIT ", text):
    errors.append("skills/unslop: no `<!-- Adapted from cursor/plugins pstack@2f87c85 skills/unslop, MIT` header")
kept = re.search(r"^## Leave as is\n.*?(?=^## |\Z)", text, re.M | re.S)
kept = kept.group(0) if kept else ""
for what, pattern in (
    ("a template's headings", r"template's headings"),
    ("the agent marker", r"agent marker"),
    ("the phrases dk-guard requires in a body", r"`dk-guard` requires[^\n]*`Not folded in: <test>: <why>`"),
    ("code", r"^- [Cc]ode\b"),
    ("other people's words in a quote", r"[Oo]ther people's words[^\n]*quote"),
    ("low quotes around a German or Polish label", r"[Ll]ow quotes[^\n]*German or Polish label"),
):
    if not re.search(pattern, kept, re.M):
        errors.append(f"skills/unslop: its ## Leave as is section does not name {what}")

lib.finish("dk:unslop")
