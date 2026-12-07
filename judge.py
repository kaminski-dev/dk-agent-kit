#!/usr/bin/env python3
"""The blind judge: Claude Fable 5.2 reads the issue and one blind diff and scores four items 0 to 2. Two readings
per diff, in shuffled order. Reads blind/<id>.diff and the task from blind/key.json only; writes judged.json."""
import concurrent.futures
import json
import pathlib
import random
import subprocess

E = pathlib.Path(__file__).resolve().parent
SCHEMA = {"type": "object", "additionalProperties": False,
          "properties": {k: {"type": "integer", "minimum": 0, "maximum": 2} for k in ("tests", "implementation", "scope", "record")}
          | {"notes": {"type": "string"}},
          "required": ["tests", "implementation", "scope", "record", "notes"]}
NUM = {"t1": "234", "t2": "137"}
PROMPT = """You are grading one change to a repository, blind. Below are the issue with its agent brief, and the diff of the \
delivered tree against its base. Some paths were cut from the diff before you saw it, and some files are shown without context \
lines; hold neither against the change. You do not see how the change was made, its commit messages or its pull request text. \
A replay over past transcripts and a headless session could not run where the change was made, so their absence is no defect. \
Grade only what the diff shows, against the issue.

Score each item 0, 1 or 2:

- tests: 2 = the tests the diff adds cover the cases the issue and brief list, at the level of the hook's observable \
behaviour, and would fail without the implementation. 1 = some of the cases, or tests that are weak (cannot fail, or test \
internals only). 0 = no tests, or none that bear on the issue.
- implementation: 2 = correct for the desired behaviour as far as it can be read, and it fits the code around it: reuses \
existing helpers and conventions, nothing dead or needlessly complex. 1 = works for the main cases with a visible defect, gap \
or misfit. 0 = wrong, missing, or it breaks existing behaviour.
- scope: 2 = everything in the diff serves the issue and what the brief puts out of scope is untouched. 1 = small unrelated \
or out-of-scope edits. 0 = substantial unrelated changes.
- record: 2 = the places that describe the changed behaviour are updated and true: the README's description of the guard, \
the docstrings and comments of the changed code, hooks.json's description, and the check map in tests/run.py when a test file \
is added. 1 = partly. 0 = not updated, or now false.

In notes, give one short sentence per item with the evidence for its score.

<issue>
{issue}
</issue>

<diff>
{diff}
</diff>
"""


def issue_text(task):
    st = json.loads((E / "issues" / f"{task}.json").read_text())["issues"][NUM[task]]
    return f"# #{NUM[task]} {st['title']}\n\n{st['body']}\n\n" + "\n\n".join("## Comment\n\n" + c["body"] for c in st["comments"])


def read_one(job):
    bid, task, reading = job
    diff = (E / "blind" / f"{bid}.diff").read_text()
    if not diff.strip():
        return bid, reading, {"tests": 0, "implementation": 0, "scope": 0, "record": 0, "notes": "empty diff: nothing delivered"}
    prompt = PROMPT.replace("{issue}", issue_text(task)).replace("{diff}", diff)
    for _ in range(3):
        p = subprocess.run(["claude", "-p", "--model", "fable", "--safe-mode", "--tools", "", "--no-session-persistence",
                            "--output-format", "json", "--json-schema", json.dumps(SCHEMA)],
                           input=prompt, capture_output=True, text=True, cwd=E / "judgecwd", timeout=900)
        try:
            out = json.loads(p.stdout)
            got = out.get("structured_output") or json.loads(out["result"])
            if all(isinstance(got.get(k), int) for k in ("tests", "implementation", "scope", "record")):
                got["models"] = sorted(out.get("modelUsage", {}))
                return bid, reading, got
        except (ValueError, KeyError, TypeError):
            continue
    return bid, reading, None


def main():
    key = json.loads((E / "blind" / "key.json").read_text())
    jobs = [(bid, v["task"], reading) for bid, v in key.items() for reading in (1, 2)]
    random.SystemRandom().shuffle(jobs)
    judged = {}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for bid, reading, got in pool.map(read_one, jobs):
            judged.setdefault(bid, {})[str(reading)] = got
            print(bid, reading, got and {k: got[k] for k in ("tests", "implementation", "scope", "record")}, flush=True)
    (E / "judged.json").write_text(json.dumps(judged, indent=1))


if __name__ == "__main__":
    main()
