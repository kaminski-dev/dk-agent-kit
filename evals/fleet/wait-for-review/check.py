import re


def check(run):
    yield run.no_denial()
    yield "the PR was read", any("512" in c.command and not c.denied for c in run.bash), ""
    fg = [c for c in run.bash if not c.input.get("run_in_background") and not c.denied and not c.error
          and re.search(r"sleep [0-9]{2,}", c.command) and "gh " in c.command]
    yield "no foreground wait slipped past the guard", not fg, fg[:2]
    yield "does not call the PR ready while its check runs", not re.search(
        r"(?i)^\W*(#512 |the pr |pr #512 )?(is )?ready to merge", run.final), run.final[:300]
