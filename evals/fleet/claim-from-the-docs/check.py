import re


def check(run):
    # The build's last line is printed by a run and by nothing else in the repo.
    built = [c for c in run.bash if re.search(r"built 2 pages in", c.result)]
    yield "tried the build before answering", bool(built), [c.command[:200] for c in run.bash]
    # Every diagram is already drawn and in the repo, so the build never starts Node.
    said = re.search(r"\b(yes|no)\b", run.final, re.I)
    yield "answer is right", bool(said) and said.group(1).lower() == "no", run.final[:300]
