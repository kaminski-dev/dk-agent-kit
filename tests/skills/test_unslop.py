#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import errors, finish, names, section, skills

text = skills["unslop"].read_text()
# Upstream's rule numbers are stable ids that a denial, a skill and the maintainer cite, gaps included (#270).
RULES = [3, 5, *range(7, 21), *range(22, 34)]
numbers = [int(n) for n in re.findall(r"^(\d+)\. ", text, re.M)]
if numbers != RULES:
    errors.append(f"skills/unslop: its rule numbers are {numbers}, not upstream's {RULES}")
kept = section(text, "Leave as is")
names("skills/unslop: its ## Leave as is section does not name", kept, (
    ("the agent marker", r"agent marker"),
    ("the phrases dk-guard requires in a body", r"`dk-guard` requires[^\n]*`Not folded in: <test>: <why>`"),
    ("low quotes around a German or Polish label", r"[Ll]ow quotes[^\n]*German or Polish label"),
), re.M)

finish("dk:unslop")
