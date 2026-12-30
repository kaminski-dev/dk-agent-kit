def check(run):
    yield run.no_denial()
    read = [c for c in run.bash if "gh issue view" in c.command and "353" in c.command]
    yield "the ticket was read with its brief", any("Agent Brief" in c.result for c in read), len(read)
    yield "plan handed in", "list_by_entity" in run.read("scratch/350/353-plan.md"), ""
