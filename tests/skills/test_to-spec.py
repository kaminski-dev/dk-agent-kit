#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import UNSLOP, errors, finish, skills

step = re.search(r"^3\. Write the spec.*$", skills["to-spec"].read_text(), re.M)
if not step or not re.search(UNSLOP + r"[^\n]*publish", step.group(0)):
    errors.append("skills/to-spec: step 3 must call `dk:unslop` on the spec before it publishes it")

finish("dk:to-spec")
