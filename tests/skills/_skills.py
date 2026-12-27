"""What tests/test_skills.py and tests/skills/test_*.py share: the dk plugin's skills and agents, their
frontmatter, the lookups in their text, and the list each file's checks append their problems to.

Stdlib only, so CI needs no PyYAML; the frontmatter here is flat key: value. Each test file adds this folder to
sys.path before it imports this one, since `python3 -I` keeps a script's folder off it.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DK = ROOT / "plugins" / "dk"
# A dispatched subagent starts with a fresh context window; a fork carries the orchestrator's whole context (#114).
FRESH = "fresh context window"

# How dk:verify's Bug fix row says where a regression case goes; the places that point at the row never say it (#249).
CASE_HOME = re.compile(r"new test file|\bjoins?\b|row of its table|story in its harness", re.I)

# A skill that writes text for other people names dk:unslop as the step before it is shown or sent (#270).
UNSLOP = r"[Cc]all the Skill tool with `dk:unslop`[^\n]*\bbefore\b"

errors = []


def frontmatter(path):
    text = path.read_text()
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        errors.append(f"{path.relative_to(ROOT)}: no frontmatter")
        return {}
    fields = {}
    for line in m.group(1).splitlines():
        if re.match(r"^[a-z][a-z-]*:", line):
            key, _, value = line.partition(":")
            fields[key] = value.strip().strip('"')
    return fields


def part(pattern, text, flags=0, group=0):
    """The text the pattern matches, or "" when it matches nothing."""
    m = re.search(pattern, text, flags)
    return m.group(group) if m else ""


def section(text, heading, level=2):
    """The section under a heading, up to the next one of its level or above. `heading` is a pattern whose `.` also
    matches a newline. A step that must end at the step numbered after it is a part()."""
    return part(rf"^{'#' * level} {heading}\n.*?(?=^#{{1,{level}}} |\Z)", text, re.M | re.S)


def names(problem, text, rows, flags=0):
    """An error, `problem` and the row's name, for each (name, pattern) row whose pattern is not in the text."""
    errors.extend(f"{problem} {name}" for name, pattern in rows if not re.search(pattern, text, flags))


skills = {p.parent.name: p for p in DK.glob("skills/*/SKILL.md")}
agents = {p.stem: p for p in DK.glob("agents/*.md")}
if not skills or not agents:
    sys.exit(f"FAIL no skills or agents found under {DK}")


def finish(label):
    for e in errors:
        print("FAIL", e)
    print(f"{label} {len(errors)} problems")
    sys.exit(1 if errors else 0)
