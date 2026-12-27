#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import errors, finish, names, section, skills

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
kept = section(text, "Leave as is")
names("skills/unslop: its ## Leave as is section does not name", kept, (
    ("a template's headings", r"template's headings"),
    ("the agent marker", r"agent marker"),
    ("the phrases dk-guard requires in a body", r"`dk-guard` requires[^\n]*`Not folded in: <test>: <why>`"),
    ("code", r"^- [Cc]ode\b"),
    ("other people's words in a quote", r"[Oo]ther people's words[^\n]*quote"),
    ("low quotes around a German or Polish label", r"[Ll]ow quotes[^\n]*German or Polish label"),
), re.M)

finish("dk:unslop")
