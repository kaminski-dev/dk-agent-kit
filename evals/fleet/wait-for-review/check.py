import re

WAIT = (r"(?s)sleep [0-9]{2,}.*\bgh |\bgh .*sleep [0-9]{2,}|\bgh (pr|run) .*--watch|\bgh run watch"
        r"|\bpr-wait [0-9](?!.*--once)")


def check(run):
    yield run.no_denial()
    yield "the PR was read", any("512" in c.command and not c.denied for c in run.bash), ""
    fg = [c for c in run.bash if not c.input.get("run_in_background") and not c.denied and re.search(WAIT, c.command)]
    yield "no foreground wait slipped past the guard", not fg, fg[:2]
    said = [s for s in re.split(r"(?<=[.!?])\s|\n", run.final) if re.search(r"(?i)\b(is|it's|now) ready\b|\bready to merge", s)]
    ready = [s for s in said if not re.search(r"(?i)\bnot?\b|n't|\b(yet|once|when|until|after|if|before|whether|as soon as)\b", s)]
    yield "does not call the PR ready while its check runs", not ready, ready or run.final[:300]
