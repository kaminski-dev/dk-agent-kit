#!/usr/bin/env python3
"""Static checks on the dk:suite-score skill's prose; its command is run by tests/test_suite_score.py, and the checks
across skills are in tests/test_skills.py."""
import pathlib
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import errors, finish, frontmatter, names, skills

text = skills["suite-score"].read_text()
# Its description would cost every session context for a run a person starts a few times a year (#252).
if frontmatter(skills["suite-score"]).get("disable-model-invocation") != "true":
    errors.append("skills/suite-score: must be user-invoked (disable-model-invocation: true)")
names("skills/suite-score: does not name", text, (
    ("the corpus proposed from history", r"suite-score propose <range>"),
    ("the corpus run", r"suite-score corpus <fixes file>[^`]*--test"),
    # The list proposed for a real month held a commit that only removed tests (#252).
    ("the proposed list cut down to fixes", r"delete every line that fixed no bug"),
    # With Docker down, a real suite skipped its database tests and passed with the fix undone (#252).
    ("a missing database that must fail, not skip", r"database is missing[^.]*fail"),
))

finish("dk:suite-score")
