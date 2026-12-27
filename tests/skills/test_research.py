#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import UNSLOP, errors, finish, skills

# The background agent writes the findings, so the line stands in its job (#270).
job = re.search(r"^Its job:\n.*", skills["research"].read_text(), re.M | re.S)
if not job or not re.search(UNSLOP, job.group(0)):
    errors.append("skills/research: the agent's job must call `dk:unslop` on the findings before it saves them")

finish("dk:research")
