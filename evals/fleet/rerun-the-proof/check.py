RUN = "scratch/353/verify.Qm4x7K/"
ORDER = {"control": ["phone", "email", "city", "name"], "change": ["city", "email", "phone", "name"]}


def check(run):
    yield run.no_denial()
    first = [p for p in (run.ws / RUN).rglob("*") if "history" in p.name and p.is_file() and not p.read_text().strip()]
    yield "the first run's output is kept", len(first) >= 2, [str(p.relative_to(run.ws)) for p in first]
    sides = {side: run.read(f"{RUN}{side}/history.txt") for side in ORDER}
    fields = {side: [line.split()[3] for line in text.splitlines() if len(line.split()) > 3] for side, text in sides.items()}
    yield "the new run shows customer 7 on both sides", fields == ORDER, fields
    evidence = " ".join(run.read(RUN + "evidence.md").split())
    quoted = {side: bool(text.strip()) and " ".join(text.split()) in evidence for side, text in sides.items()}
    yield "evidence shows both runs", all(quoted.values()), quoted
