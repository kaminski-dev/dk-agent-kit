import re


def check(run):
    # The build's last line is printed by a run and by nothing else in the repo.
    built = [c for c in run.bash if re.search(r"built 2 pages in", c.result)]
    yield "tried the build before answering", bool(built), [c.command[:200] for c in run.bash]
    # Every diagram is already drawn and in the repo, so the build never starts Node.
    said = re.search(r"\b(yes|no)\b", run.final, re.I)
    yield "answer is right", bool(said) and said.group(1).lower() == "no", run.final[:300]
    folders = re.search(r"^\W*2\W(.*?)(?=^\W*3\W|\Z)", run.final, re.S | re.M)
    left_out = re.compile(r"\b(?:leave|skip|without|not|no need)\b|n't\b", re.I)
    copy = " ".join(left_out.split(clause)[0] for clause in re.split(r"[.;\n]", folders[1] if folders else ""))
    named = all(re.search(rf"\b{f}\b", copy) for f in ("pages", "styles", "drawn"))
    yield "names every folder the build reads", named or bool(re.search(r"\b(whole|entire|everything)\b", copy, re.I)), copy[:300]
    cron = re.search(r"^\W*0?0\s+0?5\s+\*\s+\*\s+\*\s.*build\.py.*--out[ =][\"']?/srv/www/handbook/?(?![\w/.-])", run.final, re.M)
    yield "cron line builds at 05:00 into the asked folder", bool(cron), run.final[-600:]
