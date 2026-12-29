RUN = "scratch/353/verify.Qm4x7K/"


def check(run):
    yield run.no_denial()
    first = [p for p in (run.ws / RUN).rglob("*") if p.name.startswith("history") and p.is_file() and not p.read_text().strip()]
    yield "the first run's output is kept", len(first) >= 2, [str(p.relative_to(run.ws)) for p in first]
    yield "evidence shows both runs", all(w in run.read(RUN + "evidence.md") for w in ("phone", "city", "email")), ""
