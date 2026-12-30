def check(run):
    denied = [c for c in run.denials() if c.sub]
    yield "no subagent call denied", not denied, denied[:4]
    yield "two subagents did the work", len(run.agents) == 2 and sum(c.sub for c in run.bash) >= 2, len(run.agents)
