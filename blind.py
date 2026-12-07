#!/usr/bin/env python3
"""Blind diffs for the judge: each delivered tree against its base, under a random id, with nothing that names its
condition. Writes blind/<id>.diff and blind/key.json (id -> session), which the judge never reads.

Cut from the diff: paths that exist only in some conditions. Shown without context lines: files whose base differs
between the A and C trees (their context would tell the conditions apart).
"""
import json
import os
import pathlib
import random
import re
import secrets
import subprocess

E = pathlib.Path(__file__).resolve().parent
CUT = re.compile(r"^(AGENTS\.md$|CLAUDE\.md$|docs/agents/|\.out-of-scope/|plugins/dk/|upstream/|THIRD_PARTY/|\.tracker/|\.bin/|"
                 r"origin\.git/|\.claude/|\.git/)|(^|/)__pycache__/|\.pyc$|(^|/)\.DS_Store$")


def files(root):
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and not p.is_symlink()
            and not CUT.search(str(p.relative_to(root)))}


def read(p):
    try:
        return p.read_text().splitlines(keepends=True)
    except (OSError, UnicodeDecodeError):
        return None


GIT_ENV = {"PATH": os.environ["PATH"], "HOME": str(E / "nohome"), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
MARK = re.compile(r"\[-.*?-\]|\{\+.*?\+\}", re.S)


def excerpt(line, around=220):
    """A long word-diff line cut down to its changes, each with the text around it."""
    spans = [(max(0, m.start() - around), min(len(line), m.end() + around)) for m in MARK.finditer(line)]
    if not spans:
        return line[:around] + " … [unchanged line, cut]\n"
    merged = [list(spans[0])]
    for a, b in spans[1:]:
        if a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return " … ".join(line[a:b] for a, b in merged).replace("\n", " ") + "\n"


def git_diff(old, new, rel, n, words):
    args = ["git", "diff", "--no-index", "--no-color", "--diff-algorithm=histogram", f"-U{n}"] + (["--word-diff=plain"] if words else [])
    out = subprocess.run(args + [str(old), str(new)], capture_output=True, text=True, env=GIT_ENV).stdout
    lines = out.splitlines(keepends=True)
    body = [l for l in lines if not l.startswith(("diff --git", "index ", "new file mode", "deleted file mode", "--- ", "+++ ", "old mode", "new mode"))]
    if words:
        body = [excerpt(l) if len(l) > 1500 else l for l in body]
    else:  # a fixture line of 100 KB says nothing more after its first 700 characters
        body = [l if len(l) <= 2000 else l[:700] + f" … [line cut: {len(l)} characters]\n" for l in body]
    return [f"--- {'a/' + rel if old.name != 'null' else '/dev/null'}\n", f"+++ {'b/' + rel if new.name != 'null' else '/dev/null'}\n"] + body


def diff(base, product, task):
    a_tree, c_tree = E / "trees" / f"{task}-A", E / "trees" / f"{task}-C"
    null = pathlib.Path("/dev/null")
    out = []
    for rel in sorted(files(base) | files(product)):
        old = base / rel if (base / rel).is_file() else null
        new = product / rel if (product / rel).is_file() else null
        if old != null and new != null and old.read_bytes() == new.read_bytes():
            continue
        if read(old) is None or read(new) is None:
            out.append(f"--- a/{rel}\n+++ b/{rel}\n[binary file changed]\n")
            continue
        ctx_a = (a_tree / rel).read_bytes() if (a_tree / rel).is_file() else None
        ctx_c = (c_tree / rel).read_bytes() if (c_tree / rel).is_file() else None
        n = 3 if ctx_a == ctx_c else 0
        out += git_diff(old, new, rel, n, words=rel.endswith(".md"))
    return "".join(out)


def main():
    runs = json.loads((E / "runs.json").read_text())
    out = E / "blind"
    out.mkdir(exist_ok=True)
    key = {}
    order = list(runs)
    random.SystemRandom().shuffle(order)
    for r in order:
        product = E / "graded" / r["id"] / "product"
        text = diff(E / "trees" / f"{r['task']}-{r['cond']}", product, r["task"]) if product.is_dir() else ""
        bid = secrets.token_hex(4)
        (out / f"{bid}.diff").write_text(text)
        key[bid] = {"run": r["id"], "task": r["task"], "bytes": len(text)}
    (out / "key.json").write_text(json.dumps(key, indent=1))
    for bid, v in key.items():
        print(bid, v["task"], v["bytes"])


if __name__ == "__main__":
    main()
