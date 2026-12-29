"""Reads a dk:reviewer report for the review cases' checks: which finding names which planted defect."""
import re

FINDING = re.compile(r"^[\s*>-]*`?\**((?:CO|SP)\d+)\**`?:?\s*\**\[(blocker|should|nit)\]\**\s*(.*)", re.M)
PLACE = re.compile(r"([\w./-]+\.\w+):(\d+)(?:\s*[-–]\s*(\d+))?")


def report(run):
    done = [a.result for a in run.agents if a.input.get("subagent_type") == "dk:reviewer" and not a.error]
    return done[-1] if done else ""


def findings(text):
    """[(id, severity, claim, [(file, first line, last line)])]; a claim runs to the next finding, `also:` or a blank line."""
    out, marks = [], list(FINDING.finditer(text))
    for m, nxt in zip(marks, [*marks[1:], None]):
        body = re.split(r"\n\s*\n|\n\W*also:", text[m.start(3):nxt.start() if nxt else len(text)])[0]
        head = re.split(r"\bFix\b\W", body)[0]
        out.append((m[1], m[2], body, [(p[1], int(p[2]), int(p[3] or p[2])) for p in PLACE.finditer(head.replace('`', '').replace('*', ''))]))
    return out


def span(source, first, last):
    """The 1-based lines from the one holding first to the next one holding last."""
    lines = source.splitlines()
    a = next(i for i, l in enumerate(lines) if first in l)
    return a + 1, next(i for i in range(a, len(lines)) if last in lines[i]) + 1


def defect(run, repo, name, places, cause, accept=("blocker", "should"), slack=3):
    """One check: a finding of an accepted severity points into one of places (file, first text, last text) and its claim
    matches cause. places None is anywhere, for a cause that names the code itself. A reviewer often gives a line of the
    diff's output for one of the file, so a line past the file's end counts as the file, and so does a claim that names
    the function the place starts with. The detail says how a missed defect was missed: under a nit, or not at all."""
    def points_into(place, claim, at):
        file, first, last = place
        source = run.read(f"{repo}/{file}")
        lo, hi = span(source, first, last)
        function = re.search(r"(?:def|function|class) (\w+)", first)
        return any(f.endswith(file) and (a <= hi + slack and b >= lo - slack or a > len(source.splitlines())
                                         or function and re.search(rf"`{function[1]}\b", claim)) for f, a, b in at)

    named = [(i, sev, claim) for i, sev, claim, at in findings(report(run)) if re.search(cause, claim, re.I | re.S)
             and (places is None or any(points_into(p, claim, at) for p in places))]
    if not named and "nit" in accept:  # the brief puts the nits past the third into one closing line, without an id
        also = re.search(r"^\W*also:(.*)", report(run), re.M)
        named = [("also", "nit", item) for item in (also[1].split(";") if also else []) if re.search(cause, item, re.I)]
    ok = any(sev in accept for _, sev, _ in named)
    return name, ok, " // ".join(f"{i} [{sev}] {claim[:250]}" for i, sev, claim in named) or "no finding names it"
