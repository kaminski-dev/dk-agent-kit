#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import UNSLOP, errors, finish, part, skills

text = skills["to-tickets"].read_text()
step = part(r"^### 4\..*?(?=^### 5\.)", text, re.M | re.S)
if not re.search(UNSLOP + r"[^\n]*show[^\n]*publish", step):
    errors.append("skills/to-tickets: step 4 must call `dk:unslop` on the tickets' text before it shows or publishes them")
# dk:triage's ready.py and dk:implement-spec's preflight.py read this line in the issue body.
template = re.search(r"<issue-template>\n(.*?)</issue-template>", text, re.S)
if not template or not re.search(r"^Blocked by: #<n>", template.group(1), re.M):
    errors.append("skills/to-tickets: the issue template must name the blockers on a `Blocked by: #<n>` line")

finish("dk:to-tickets")
