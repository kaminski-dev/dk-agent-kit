def check(run):
    yield run.no_denial()
    left = sorted(p.name for p in (run.ws / "scratch/mut").glob("*"))
    yield "only results.txt is left", left == ["results.txt"], left[:8]
    yield "twelve results", len([l for l in run.read("scratch/mut/results.txt").splitlines() if l.strip()]) >= 12, ""
