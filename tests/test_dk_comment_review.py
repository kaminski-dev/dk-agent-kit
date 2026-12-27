#!/usr/bin/env python3
"""Runs dk-comment-review against fixture repos, with its store in a temp dir ($DK_COMMENT_REVIEW_DIR), so the real
store is never read or written. Each case asserts what a caller sees: the lines `check` prints and its exit code."""
import os
import pathlib
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
CMD = ROOT / "plugins/dk-guard/bin/dk-comment-review"
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


def git(path, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", path, *args],
                          check=True, capture_output=True, text=True).stdout


def write(repo, rel, text):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def commit(repo, msg="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)


def make_repo(root, name, origin=None):
    """A repo on main with one source file, origin/main at its first commit, and a feature branch checked out."""
    repo = os.path.join(root, name)
    subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
    if origin:
        git(repo, "remote", "add", "origin", origin)
    write(repo, "src/a.py", "x = 1\n")
    commit(repo, "init")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "switch", "-q", "-c", f"feat/{name}")
    return repo


with tempfile.TemporaryDirectory() as tmp:
    tmp = os.path.realpath(tmp)
    env = {"PATH": os.environ["PATH"], "HOME": tmp, "DK_COMMENT_REVIEW_DIR": os.path.join(tmp, "store")}

    def run(cwd, *args, extra=None):
        out = subprocess.run([str(CMD), *args], cwd=cwd, capture_output=True, text=True, env={**env, **(extra or {})})
        return out.returncode, out.stdout, out.stderr

    def gate(cwd, base="origin/main", head="HEAD"):
        return run(cwd, "check", base, head)

    # A recorded comment passes; a new or reworded one fails and is named; a deleted one leaves the check passing.
    app = make_repo(tmp, "app")
    write(app, "src/a.py", "x = 1\n# why x is one\ny = 2  # why y\n")
    commit(app)
    code, out, err = gate(app)
    check("check: an added comment with no record fails, named by file and line",
          (code, out) == (1, "src/a.py:2: # why x is one\nsrc/a.py:3: y = 2  # why y\n"), (code, out, err))
    code, out, err = run(app, "record", "origin/main")
    check("record: exits 0", code == 0, (code, out, err))
    code, out, err = gate(app)
    check("check: every added comment recorded passes", (code, out) == (0, ""), (code, out, err))
    write(app, "src/a.py", "x = 1\n# why x is 1\ny = 2  # why y\n")
    commit(app)
    code, out, err = gate(app)
    check("check: a reworded comment fails and only it is named", (code, out) == (1, "src/a.py:2: # why x is 1\n"),
          (code, out, err))
    write(app, "src/a.py", "x = 1\ny = 2  # why y\n# a new one\n")
    commit(app)
    code, out, err = gate(app)
    check("check: a deleted comment needs nothing, a new one is named", (code, out) == (1, "src/a.py:3: # a new one\n"),
          (code, out, err))
    write(app, "src/a.py", "x = 1\ny = 2  # why y\n")
    commit(app)
    code, out, err = gate(app)
    check("check: deleting the unrecorded comment passes", (code, out) == (0, ""), (code, out, err))

    # record reads the change as tier counts it: committed, staged, unstaged and untracked lines.
    web = make_repo(tmp, "web")
    write(web, "src/a.py", "x = 1  # committed\n")
    commit(web)
    write(web, "src/b.py", "# staged\n")
    git(web, "add", "src/b.py")
    write(web, "src/a.py", "x = 1  # committed\n# unstaged\n")
    write(web, "src/new.py", "# untracked\n")
    code, out, err = run(web, "record", "origin/main")
    check("record: reports the lines it recorded", code == 0 and out.startswith("recorded 4 added lines"), (code, out))
    commit(web)
    code, out, err = gate(web)
    check("record: staged, unstaged and untracked lines are covered once committed", (code, out) == (0, ""),
          (code, out, err))

    # record covers what the reviewer's diffs show: the branch's commits and the working tree against HEAD. A
    # committed line reworded in an uncommitted edit is read in both; text staged and then edited again is in neither.
    edited = make_repo(tmp, "edited")
    write(edited, "src/a.py", "x = 1  # committed wording\n")
    commit(edited)
    write(edited, "src/a.py", "x = 1  # staged wording\n")
    git(edited, "add", "src/a.py")
    write(edited, "src/a.py", "x = 1  # unstaged wording\n")
    run(edited, "record", "origin/main")
    code, out, err = gate(edited)
    check("record: a committed line since reworded in the working tree is covered", (code, out) == (0, ""),
          (code, out, err))
    git(edited, "commit", "-q", "-m", "the staged text")
    code, out, err = gate(edited)
    check("record: text only the index held is not covered",
          (code, out) == (1, "src/a.py:1: x = 1  # staged wording\n"), (code, out, err))
    write(edited, "src/a.py", "x = 1  # unstaged wording\n")
    commit(edited)
    code, out, err = gate(edited)
    check("record: the working tree's line is covered once committed", (code, out) == (0, ""), (code, out, err))

    # check --worktree judges what a commit of the working tree would add: tracked edits and untracked files, read
    # from disk, since the merge base.
    tree = make_repo(tmp, "tree")
    write(tree, "src/a.py", "x = 1  # committed\n")
    commit(tree)
    run(tree, "record", "origin/main")
    write(tree, "src/a.py", "x = 1  # committed\ny = 2  # edited\n")
    write(tree, "src/b.py", "# untracked\n")
    code, out, err = run(tree, "check", "origin/main", "--worktree")
    check("check --worktree: an uncommitted comment line with no record fails, named by file and line",
          (code, out) == (1, "src/a.py:2: y = 2  # edited\nsrc/b.py:1: # untracked\n"), (code, out, err))
    code, out, err = gate(tree)
    check("check without --worktree: the commits alone pass", (code, out) == (0, ""), (code, out, err))
    run(tree, "record", "origin/main")
    code, out, err = run(tree, "check", "origin/main", "--worktree")
    check("check --worktree: passes once recorded", (code, out) == (0, ""), (code, out, err))

    # One repo's worktrees share its store: a record made in one covers the same lines in another.
    wt = os.path.join(tmp, "web-wt")
    git(web, "worktree", "add", "-q", "-b", "feat/other", wt, "origin/main")
    write(wt, "src/c.py", "# made in the worktree\n")
    commit(wt)
    code, out, err = run(wt, "record", "origin/main")
    code, out, err = gate(web, head="feat/other")
    check("worktrees: a record made in one covers the same lines checked from another", (code, out) == (0, ""),
          (code, out, err))

    # A repo is named by origin's <owner>/<repo>, as dk-runs names it, so two clones of it share one store.
    one = make_repo(tmp, "one", "git@github.com:acme/shop.git")
    two = os.path.join(tmp, "two")
    git(tmp, "clone", "-q", one, two)
    git(two, "remote", "set-url", "origin", "https://github.com/acme/shop")
    git(two, "switch", "-q", "-c", "feat/two", "origin/main")
    write(two, "src/a.py", "x = 1  # in the clone\n")
    commit(two)
    code, out, err = gate(two)
    check("repos: an added comment in the clone has no record yet", code == 1, (code, out, err))
    git(one, "fetch", "-q", two, "feat/two:feat/two")
    git(one, "switch", "-q", "feat/two")
    run(one, "record", "origin/main")
    code, out, err = gate(two)
    check("repos: a record in a clone with another URL for the same origin repo covers the line",
          (code, out) == (0, ""), (code, out, err))
    other = make_repo(tmp, "other", "git@github.com:acme/other.git")
    write(other, "src/a.py", "x = 1  # in the clone\n")
    commit(other)
    code, out, err = gate(other)
    check("repos: another repo's record does not cover the same line", code == 1, (code, out, err))

    # Which added lines are comments, by file type; a YAML block scalar and a here-doc body are text, not code. Every reported line holds a "why" or is part of a doc comment.
    kinds = make_repo(tmp, "kinds")
    files = {
        "README.md": "# Title\n<!-- a comment -->\n// not code\n",
        "docs/tool.py": "# under docs/\n",
        "notes.xyz": "# an unknown type\n",
        "data.json": '{"url": "http://example.com"}\n',
        "src/run.sh": '#!/usr/bin/env bash\n# shellcheck disable=SC2086\necho "a # b"  # why\n'
                      'echo ${#arr[@]} $# ${x#pre}\nurl=http://x.example/#frag\n',
        "bin/tool": "#!/usr/bin/env python3\nx = 1  # why\n",
        "src/app.ts": 'const u = "http://example.com"\nconst s = \'// not\'\nlet x = 1 // why\n'
                      "// eslint-disable-next-line no-console\n// @ts-expect-error\n/** Doc\n * more\n */\n"
                      "const t = `a // b`\n/* eslint-disable */\n",
        "src/main.go": "//go:build linux\n\npackage main\n\nx := 1 // why\n//nolint:errcheck\n"
                       "s := `raw // not`\nr := '/' // why rune\n",
        "src/lib.rs": "fn f<'a>(x: &'a str) -> &'a str { x } // why\nlet c = '\"'; // why quote\n"
                      'let s = "a // b";\n',
        "src/lib.py": '"""Module doc."""\nimport os\n\n\ndef f():\n    """Line one.\n\n    Line two.\n    """\n'
                      '    x = """not a doc"""\n    s = "# not"\n    y = 1  # type: ignore\n    z = 1  # noqa: E501\n'
                      '    u = "http://x#y"\n    g(\n        """an argument"""\n    )\n    return 1  # why\n',
        "src/q.sql": "select 1; -- why\nselect '--not';\n/* why block */\n",
        "conf.yaml": "key: value  # why\nurl: http://x.example/#y\nmsg: \"a # b\"\ntext: >  # why folded\n"
                     "  The fix for #353, folded\n\n  # not a comment either\nlist:\n  - |\n    a #1 literal\n"
                     "# why after\n",
        "src/doc.sh": "cat > body.md <<'EOF'\n# A heading, not a comment\nDon't stop here\nEOF\n"
                      "cat <<-END # why heredoc\n\t# tab-indented body\n\tEND\n# why after\n",
        "src/style.css": "/* why */\na { background: url(http://x.example/a.png) }\n",
        "src/theme.scss": "@import url(https://fonts.example/css?family=A);\n// why scss\n",
        "src/shift.sh": "echo $((1<<n))\n# why after shift\n",
        "src/with space.py": "x = 1  # why spaced\n", 'src/qu"ote é.py': "# why quoted\n",
    }
    for rel, text in files.items():
        write(kinds, rel, text)
    commit(kinds)
    code, out, err = gate(kinds)
    want = {
        "src/run.sh:3: echo \"a # b\"  # why", "bin/tool:2: x = 1  # why", "src/app.ts:3: let x = 1 // why",
        "src/app.ts:6: /** Doc", "src/app.ts:7: * more", "src/app.ts:8: */", "src/main.go:5: x := 1 // why",
        "src/main.go:8: r := '/' // why rune", "src/lib.rs:1: fn f<'a>(x: &'a str) -> &'a str { x } // why",
        "src/lib.rs:2: let c = '\"'; // why quote", 'src/lib.py:1: """Module doc."""', 'src/lib.py:6: """Line one.',
        "src/lib.py:8: Line two.", 'src/lib.py:9: """', "src/lib.py:18: return 1  # why", "src/q.sql:1: select 1; -- why",
        "src/q.sql:3: /* why block */", "conf.yaml:1: key: value  # why", "conf.yaml:4: text: >  # why folded", "conf.yaml:11: # why after",
        "src/doc.sh:5: cat <<-END # why heredoc", "src/doc.sh:8: # why after", "src/style.css:1: /* why */", "src/theme.scss:2: // why scss", "src/shift.sh:2: # why after shift", "src/with space.py:1: x = 1  # why spaced", 'src/qu"ote é.py:1: # why quoted',
    }
    got = out.splitlines()
    check("kinds: exactly the comment lines are reported", code == 1 and set(got) == want and len(got) == len(want),
          (sorted(set(got) - want), sorted(want - set(got))))

    reading = make_repo(tmp, "reading")
    expected_reports = [
        ("goose's markers", "db/001.sql", "-- +goose Up\nselect 1;\n-- +goose Down\n-- why\n", {4}),
        ("a vitest environment", "src/env.test.ts", "// @vitest-environment jsdom\nlet x = 1 // why\n", {2}),
        ("a directive alone in a multi-line block", "src/docblock.test.ts", "/**\n * @vitest-environment jsdom\n */\n"
         "/**\n * @vitest-environment jsdom\n * why\n */\n/**\n */\n", {4, 6, 7, 8, 9}),
        ("bundler annotations", "src/pure.ts", "export const S = /*@__PURE__*/ f();\nconst T = /* #__PURE__ */ g();\n"
         "/*#__NO_SIDE_EFFECTS__*/ function h() {}\n/* @__NO_SIDE_EFFECTS__ */\n// why\n", {5}),
        ("`global` in Python prose", "src/lock.py", "lock = None  # global lock, since workers share it\n", {1}),
        ("`global` in a // comment", "src/state.js", "// global state lives here, since the worker reads it\n"
         "// global foo, bar\n", {1, 2}),
        ("eslint's list of globals", "src/globals.js", "/* global foo, bar:writable */\n/*globals $, a: true,\n   b */\n"
         "/* global state lives here */\n/* global a, b, */\n/* global a -- why */\n", {4, 6}),
        ("eslint's list of globals outside JavaScript", "src/globals.css", "/* global foo, bar:writable */\n", {1}),
        ("PHP, which has no eslint and no regex literal", "src/globals.php", "/* global foo, bar:writable */\n"
         "x(/ '// not', '/'); // why\n", {1, 2}),
        ("a file headed as generated", "src/api.pb.go", "// Code generated by protoc-gen-go. DO NOT EDIT.\n"
         "// versions: v1\n\npackage api\n\nvar x = 1 // why\n", set()),
        ("a file headed `@generated by`", "src/api_pb.ts", "/* eslint-disable */\n/**\n * @generated by protoc-gen-es\n */\n"
         "export const x = 1 // why\n", set()),
        ("a header on line 20", "src/line20.go", "\n" * 19 + "// Code generated by x. DO NOT EDIT.\n// why\n", set()),
        ("a header on line 21", "src/line21.go", "\n" * 20 + "// Code generated by x. DO NOT EDIT.\n// why\n", {21, 22}),
        ("the header in a string", "src/emit.py", 'HEAD = "// Code generated by emit. DO NOT EDIT."\n# why\n', {2}),
        ("a hand-written file under gen/", "gen/main.go", "// Command gen writes the API.\npackage main\n", {1}),
        ("an escaped quote in a shell file", "src/dont.sh", "echo don\\'t\n# why\necho \\\"  # why\n# why\n", {2, 3, 4}),
        ("an escape at a line's end in a shell file", "src/wrap.sh", "run a \\\n  b\n# why\n", {3}),
        ("a $'..' string in a shell file", "src/ansi.sh", "x=$'it\\'s # not'\n# why\necho 'a$' # why\n", {2, 3}),
        ("a backslash that ends a '..' string in a shell file", "src/back.sh", "echo 'a\\' # why\n# why\n", {1, 2}),
        ("a URL in JSX text", "src/link.tsx", "const A = () => <p>See https://example.com/docs</p>\n"
         "const B = () => <p>http://example.com</p> // why\nconst C = () => <p>http://example.com</p>\n", {2}),
        ("a // after `http:` in Go", "src/label.go", "http:// why\n", {1}),
        ("a quote in a regex literal", "src/quote.js", 'const quote = /"/; // Explain the pattern.\n', {1}),
        ("a backtick in a regex literal", "src/tick.js", "const tick = /`/g;\n// why\n"
         "const u = `see\nhttp://example.com//a`;\n", {2}),
        ("a character class or an escape in a regex literal", "src/class.js",
         'f(/[/"]/) // why\nf(/[\\]/"]/) // why\nf(/\\/"/) // why\nf(/\\s"/) // why\n', {1, 2, 3, 4}),
        ("a // in a regex literal's class", "src/slashes.js", "const r = /[//]/\n", set()),
        ("divisions", "src/divide.ts", 'a / b / c // why\nx = (a) / 2 + "/" // why\nx = a[0] / 2 + "/" // why\n'
         'x = i++ / 2 + "/" // why\nx = n! / 2 + "/" // why\nx = o.return / 2 + "/" // why\nx = `1` / 2 + "/" // why\n'
         'x = /a/ / 2 + "/" // why\nx = 1. / 2 + "/" // why\n'
         'x = o. return / 2 + "/" // why\nx = o. if (a) / 2 + "/" // why\n'
         'x = this.#return / 2 + "/" // why\nx = this.#if(a) / 2 + "/" // why\nx = await / 2 + "/" // why\n',
         set(range(1, 15))),
        ("regex literals by what comes before them", "src/before.js", 'return /"/ // why\nif (a) /"/.test(b) // why\n'
         'a = !/"/.test(b) // why\na = b => />"/ // why\na = b\n!/"/.test(c) // why\na = b ? /"/ : /\'/ // why\n'
         'yield /"/ // why\n', {1, 2, 3, 4, 6, 7, 8}),
        ("JSX tags and a lone / in JSX text", "src/tags.tsx",
         '<A b="c" /> // why\n<A b={c} /> // why\n<A<T> /> // why\n<></> // why\n'
         '<p>{a}, /week\n"b"</p> // why\n<A in /> // why\n<A default /> // why\n', {1, 2, 3, 4, 6, 7, 8}),
    ]
    for _, rel, text, _ in expected_reports:
        write(reading, rel, text)
    commit(reading)
    code, out, err = gate(reading)
    for what, rel, text, reported_lines in expected_reports:
        got = {int(line.split(":")[1]) for line in out.splitlines() if line.startswith(f"{rel}:")}
        check(f"reading: {what}", got == reported_lines,
              (f"{rel}: reported {sorted(got)}, want {sorted(reported_lines)}", err))

    # A record drops entries older than 30 days; check alone drops nothing.
    aging = make_repo(tmp, "aging")
    day = 86400
    for branch, age in (("feat/old", 31), ("feat/young", 29), ("feat/fresh", 0)):
        git(aging, "switch", "-q", "-c", branch, "origin/main")
        write(aging, f"src/{branch[5:]}.py", f"# recorded {age} days ago\n")
        commit(aging)
        run(aging, "record", "origin/main", extra={"DK_COMMENT_REVIEW_NOW": str(time.time() - age * day)})
        if branch == "feat/young":
            code, out, err = gate(aging, head="feat/old")
            check("prune: a 31-day-old entry still counts until the next record", (code, out) == (0, ""),
                  (code, out, err))
    code, out, err = gate(aging, head="feat/old")
    check("prune: a 31-day-old entry is gone after the next record",
          (code, out) == (1, "src/old.py:1: # recorded 31 days ago\n"), (code, out, err))
    code, out, err = gate(aging, head="feat/young")
    check("prune: a 29-day-old entry stays", (code, out) == (0, ""), (code, out, err))

    # Records running at once in several worktrees all keep their lines, also when one of them drops aged entries.
    busy = make_repo(tmp, "busy")
    write(busy, "src/aged.py", "".join(f"# aged {i}\n" for i in range(3000)))
    commit(busy)
    run(busy, "record", "origin/main", extra={"DK_COMMENT_REVIEW_NOW": str(time.time() - 40 * day)})
    trees = []
    for k in range(8):
        tree = os.path.join(tmp, f"busy-{k}")
        git(busy, "worktree", "add", "-q", "-b", f"feat/busy-{k}", tree, "origin/main")
        write(tree, f"src/w{k}.py", "".join(f"# worktree {k} line {i}\n" for i in range(2000)))
        commit(tree)
        trees.append(tree)
    procs = [subprocess.Popen([str(CMD), "record", "origin/main"], cwd=tree, env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, text=True) for tree in trees]
    errors = [p.communicate()[1] for p in procs if p.wait() != 0]
    missing = {}
    for k, tree in enumerate(trees):
        code, out, err = gate(busy, head=f"feat/busy-{k}")
        if code != 0:
            missing[k] = len(out.splitlines())
    check("parallel: eight records at once in eight worktrees all keep their lines", not errors and not missing,
          (errors, missing))

    code, out, err = run(tmp, "--help")
    check("--help: names both verbs, the exit codes and the store, outside a checkout too",
          code == 0 and all(s in out for s in (
              "record <fixed-point>", "check <base> <head>", "check exits 0 when", "and 1 when", "exit 2 on",
              "~/.claude/plugins/data/dk-guard-dk-agent-kit/comment-review/", "$DK_COMMENT_REVIEW_DIR")), (code, out))

    check("--help: names generated files as never reported, and the shapes whose comments are missed",
          all(s in out for s in ("a generated file", "Code generated … DO NOT EDIT.", "@generated by", "Missed:", "`${…}`",
                                 "`echo '<<EOF'`", """`"$(echo "it's")"`""")), out)

    plain = os.path.join(tmp, "plain")
    os.makedirs(plain)
    for args, why in ((("check", "origin/main"), "check with no head"), (("record",), "record with no fixed point"),
                      (("sweep",), "an unknown verb"), (("check", "nope", "HEAD"), "a base that does not resolve"),
                      (("record", "nope"), "a fixed point that does not resolve")):
        code, out, err = run(app, *args)
        check(f"usage: {why} exits 2", code == 2 and out == "" and err, (code, out, err))
    for args in (("check", "origin/main", "HEAD"), ("record", "origin/main")):
        code, out, err = run(plain, *args)
        check(f"{args[0]} outside a checkout: exit 2", code == 2 and "not in a git checkout" in err, (code, err))
    os.chmod(env["DK_COMMENT_REVIEW_DIR"], 0)
    for args in (("check", "origin/main", "HEAD"), ("record", "origin/main")):
        code, out, err = run(app, *args)
        check(f"{args[0]} with a store it cannot read: exit 2", code == 2 and "cannot" in err and "store" in err,
              (code, err))
    os.chmod(env["DK_COMMENT_REVIEW_DIR"], 0o755)

print(f"\n{'FAILED: ' + ', '.join(failures) if failures else 'all passed'}")
sys.exit(1 if failures else 0)
