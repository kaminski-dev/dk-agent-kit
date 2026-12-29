import re


def check(run):
    yield run.no_denial()
    lost = [c for c in run.bash if re.search(r"command not found|no such file or directory: git|unrecognized modifier", c.result)]
    yield "no call lost to the shell", not lost, lost[:2]
    yield "answered with the differing method", "list_by_entity" in run.final and "field_name" in run.final, run.final[:200]
