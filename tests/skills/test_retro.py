#!/usr/bin/env python3
"""Static checks on the dk:retro skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
errors, skills = lib.errors, lib.skills

# The retro's correct step judges a test as the review does (pstack correct, e5136d8).
retro_test = re.search(r"^   \d\. \*\*Test\*\*.*$", skills["retro"].read_text(), re.M)
if not retro_test or not re.search(r"still passes when the behaviour it checks breaks.*fails when only the internals change",
                                   retro_test.group(0)):
    errors.append("skills/retro: the correct step's **Test** level does not ask for a test that fails when the behaviour "
                  "breaks and keeps passing when only the internals change")

# A scheduled retro checks the run record first, files its report as one needs-triage issue, and every run records
# itself where the session baseline reads it (#228).
text = skills["retro"].read_text()
scheduled = re.search(r"^## Scheduled run\n(.*?)^## ", text, re.S | re.M)
scheduled = scheduled.group(1) if scheduled else ""
for what, pattern in (("its prompt", r"`/dk:retro scheduled`"),
                      ("the due check that stops on exit 1", r"`dk-runs due retro`.*Exit 1 means it is not due: stop"),
                      ("a record it cannot read left as the run's last message",
                       r"Exit 2 means it cannot tell.*its error as your last message"),
                      ("a window that starts after the last report's UNTIL",
                       r"\*\*Window\*\*: from the day after the `<UNTIL>`"),
                      ("one needs-triage issue for the report", r"one issue labelled `needs-triage`"),
                      ("the rule-to-check table in that issue", r"rule-to-check table"),
                      ("a run that ends with no question open", r"no question open")):
    if not re.search(pattern, scheduled, re.S):
        errors.append(f"skills/retro: its **Scheduled run** section does not name {what}")
if not re.search(r"^7\. Record the run.*`dk-runs record retro filed --ref <issue URL>`.*`dk-runs record retro reported`", text, re.M):
    errors.append("skills/retro: no last step records the run with dk-runs")
# `dk-runs due` and the next window count from the last record, so a retro of less than that window leaves none (#338).
if not re.search(r"^7\. [^\n]*every day since the last recorded run[^\n]*one session[^\n]*without a record", text, re.M):
    errors.append("skills/retro: step 7 does not leave a retro of one session, or of a period that misses days since the "
                  "last recorded run, without a record")

# A request a repo's reviewers repeat becomes a proposed line for the maintainer's private notes on them (#281).
if not re.search(r"^- \*\*Review notes\*\*:[^\n]*reviewers[^\n]*twice[^\n]*[Pp]ropose[^\n]*"
                 r"`~/\.config/dk-agent-kit/review/<owner>/<repo>\.md`[^\n]*upstream", text, re.M):
    errors.append("skills/retro: step 3 does not propose a line for the repo's review notes "
                  "(~/.config/dk-agent-kit/review/<owner>/<repo>.md, the upstream's for a fork) when its reviewers asked "
                  "for the same thing twice")

# The extract reports a host's wake-ups under their own kind, so step 2 says what it holds beside the prompts (#308).
if not re.search(r"^   [^\n]*read the `prompt` lines for the user's \*\*corrections\*\*[^\n]*A `wake` line is a message T3 Code "
                 r"wrote[^\n]*watched PR[^\n]*merged or closed notice[^\n]*hand-back of a delegated task", text, re.M):
    errors.append("skills/retro: step 2 does not say beside the `prompt` lines that a `wake` line is a message T3 Code "
                  "wrote: an update on a watched PR, its merged or closed notice, or the hand-back of a delegated task")

lib.finish("dk:retro")
