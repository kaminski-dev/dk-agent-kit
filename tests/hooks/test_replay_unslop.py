#!/usr/bin/env python3
"""Runs extract_texts.py on small synthetic transcripts and replay_history.py --unslop on what it writes, and
replay_history.py on Bash commands, alone and against a base ref. Every transcript, text and command is written for
this test."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
TMP = tempfile.TemporaryDirectory(prefix="replay-unslop-")
DIR = pathlib.Path(TMP.name).resolve()
WORK = DIR / "work"
WORK.mkdir()
failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(name)


class Projects:
    """A transcript root: call() adds a tool call to a transcript, one minute after the one before it."""
    made = 0

    def __init__(self):
        Projects.made += 1
        self.root, self.n = DIR / f"projects-{Projects.made}", 0

    def add(self, record, file="-work/s1.jsonl"):
        path = self.root / file
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a") as f:
            f.write((record if isinstance(record, str) else json.dumps(record, separators=(",", ":"))) + "\n")

    def call(self, name, file="-work/s1.jsonl", day="2026-12-10", id=None, error=False, denial=None, cwd=str(WORK), **tool_input):
        self.n += 1
        id, ts = id or f"toolu_{self.n}", f"{day}T{10 + self.n // 60}:{self.n % 60:02}:00.000Z"
        self.add({"type": "assistant", "timestamp": ts, "sessionId": "s1", "cwd": cwd, "message": {
            "role": "assistant", "content": [{"type": "tool_use", "id": id, "name": name, "input": tool_input}]}}, file)
        if error or denial:
            self.add({"type": "user", "timestamp": ts, "sessionId": "s1", "cwd": cwd, "message": {"content": [
                {"type": "tool_result", "tool_use_id": id, "is_error": True, "content": "no"}]},
                **({"toolDenialKind": denial} if denial else {})}, file)
        return self

    def bash(self, command, **more):
        return self.call("Bash", command=command, **more)

    def extract(self, since="2026-12-01", until="2026-12-31", out=None):
        self.out = out or self.root.with_suffix(".jsonl")
        return subprocess.run([sys.executable, "-I", str(HERE / "extract_texts.py"), since, until, str(self.out),
                               "--projects-dir", str(self.root)], capture_output=True, text=True, timeout=60)

    def texts(self, **window):
        """[(channel, text)] of the extract, a text that is not readable as None and one the call does not give as ""."""
        run = self.extract(**window)
        if run.returncode:
            return run.stderr
        self.rows = [json.loads(line) for line in open(self.out)]
        return [(t["channel"], t["text"]) for row in self.rows for t in row["texts"]]


def bash_case(name, command, want):
    got = Projects().bash(command).texts()
    check(name, got == want, got)


COMMIT = "git commit"
for name, command, want in [
    ("-m", "git add -A && git commit -qm 'Fix it'", "Fix it"),
    ("-F - with a here-doc", "git commit -F - <<'EOF'\nFix it\n\nBody.\nEOF", "Fix it\n\nBody."),
    ("a here-doc in -m", "git commit -m \"$(cat <<'EOF'\nFix it\nEOF\n)\"", "Fix it"),
    ("--amend --no-edit gives no text", "git commit --amend --no-edit", ""),
    ("a message piped in", "make-message | git commit -F -", None),
    ("a message that is one expansion", "git commit -m \"$(make-message)\"", None),
]:
    bash_case(f"git commit: {name}", command, [(COMMIT, want)])
bash_case("two commits in one call", "git commit -m One; git -C /x commit -m Two", [(COMMIT, "One"), (COMMIT, "Two")])
bash_case("a commit named in quotes sends nothing", "echo 'git commit -m x'; git log", [])

for command, name in [
    ("gh pr create --title T --body 'A text'", "gh pr create"),
    ("gh pr new -t T -b 'A text'", "gh pr create"),
    ("gh -R a/b pr edit 5 --add-label x --body='A text'", "gh pr edit"),
    ("gh issue create -t T --label a --body \"$(cat <<'EOF'\nA text\nEOF\n)\"", "gh issue create"),
    ("B=$(cat <<'EOF'\nA text\nEOF\n)\ngh issue edit 5 --title \"$(date)\" --body \"$B\"", "gh issue edit"),
    ("gh issue comment 5 --body-file - <<'EOF'\nA text\nEOF", "gh issue comment"),
    ("cat <<'EOF' | gh issue comment 5 -F -\nA text\nEOF", "gh issue comment"),
    ("gh pr review 5 -a -b 'A text'", "gh pr review"),
    ("gh pr review 5 --request-changes -b'A text'", "gh pr review"),
]:
    bash_case(command, command, [(name, "A text")])
bash_case("gh pr edit with a label alone gives no text", "gh pr edit 5 --add-label x", [("gh pr edit", "")])
bash_case("a body with an expansion keeps it", "gh pr comment 5 --body \"In $(date) we stop\"",
          [("gh pr comment", "In $() we stop")])
bash_case("a command the guard cannot read, which it denies, sends nothing", "gh pr comment 5 --body 'A text'; echo 'x", [])
bash_case("reads and help send nothing", "gh pr view 5; gh issue list; gh pr create --help", [])

F = str(WORK / "body.md")
SEND = f"gh issue comment 5 --body-file {F}"


def file_case(name, project, want):
    got = project.bash(SEND).texts()
    check(name, got[-1:] == [("gh issue comment", want)], got)


file_case("a file that is gone: the session's Write", Projects().call("Write", file_path=F, content="A text"), "A text")
file_case("the last Write before the call", Projects().call("Write", file_path=F, content="Old")
          .call("Write", file_path=F, content="New"), "New")
got = Projects().call("Write", file_path=F, content="Old").bash(SEND).call("Write", file_path=F, content="New").texts()
check("a Write after the call is not read", got == [("gh issue comment", "Old")], got)
file_case("a Write that failed changed nothing", Projects().call("Write", file_path=F, content="Old")
          .call("Write", file_path=F, content="New", error=True), "Old")
file_case("an Edit is applied", Projects().call("Write", file_path=F, content="a b a")
          .call("Edit", file_path=F, old_string="a", new_string="c", replace_all=True)
          .call("Edit", file_path=F, old_string="b", new_string="d"), "c d c")
file_case("an Edit a transcript repeats is applied once", Projects().call("Write", file_path=F, content="a")
          .call("Edit", id="toolu_e", file_path=F, old_string="a", new_string="aa")
          .call("Edit", id="toolu_e", file_path=F, old_string="a", new_string="aa"), "aa")
file_case("a subagent's Write", Projects().call("Write", file_path=F, content="A text", file="-work/s1/subagents/a.jsonl"),
          "A text")
file_case("a subagent's Write over the session's", Projects().call("Write", file_path=F, content="Old")
          .call("Write", file_path=F, content="New", file="-work/s1/subagents/a.jsonl"), "New")
got = Projects().call("Write", file_path=F, content="Old").bash(SEND) \
    .call("Write", file_path=F, content="New", file="-work/s1/subagents/a.jsonl").texts()
check("a subagent's Write after the call is not read", got == [("gh issue comment", "Old")], got)
file_case("a Write before the window", Projects().call("Write", file_path=F, content="A text", day="2026-11-30"), "A text")
file_case("another session's Write is not this one's",
          Projects().call("Write", file_path=F, content="A text", file="-work/s2.jsonl"), None)
file_case("an earlier call's here-doc", Projects().bash(f"cat > {F} <<'EOF'\nOne\nEOF")
          .bash("cat >> body.md <<'EOF'\nTwo\nEOF"), "One\nTwo")
file_case("a here-doc that appends to a Write", Projects().call("Write", file_path=F, content="One\n")
          .bash("cat >> body.md <<'EOF'\nTwo\nEOF"), "One\nTwo")
for change in (f"sed -i 's/A/B/' {F}", f"make-text > {F}", f"python3 - <<'EOF'\nopen('{F}', 'w')\nEOF", "mv other.md body.md"):
    file_case(f"a file another command changed since: {change.split()[0]}",
              Projects().call("Write", file_path=F, content="A text").bash(change), None)
file_case("a command that only reads the file", Projects().call("Write", file_path=F, content="A text")
          .bash(f"sed -n 1p {F}; wc -l {F}"), "A text")
file_case("no Write at all", Projects(), None)
got = Projects().bash(f"cat > body.md <<'EOF'\nA text\nEOF\ngh pr create --body \"$(cat {F})\"").texts()
check("a here-doc of the same call, read back with cat", got == [("gh pr create", "A text")], got)
got = Projects().call("Write", file_path=F, content="Fix it").bash("git commit -F body.md").texts()
check("git commit -F reads the session's Write too", got == [(COMMIT, "Fix it")], got)
got = Projects().call("Write", file_path="/Users/someone/b.md", content="A text") \
    .bash("gh pr create -F ~/b.md", cwd="/Users/someone/work").texts()
check("~ is the home of the machine the session ran on", got == [("gh pr create", "A text")], got)

pathlib.Path(F).write_text("On disk")
os.utime(F, (1765000000, 1765000000))  # before every call
file_case("a file on disk no one changed since the call", Projects(), "On disk")
file_case("the session's Write over an older file on disk", Projects().call("Write", file_path=F, content="A text"), "A text")
os.utime(F, (4000000000, 4000000000))
file_case("a file on disk changed after the call is not what it sent", Projects(), None)
os.remove(F)

got = Projects().bash(f"printf '%s\\n' 'A text' '' 'More.' > {F}").bash(SEND).texts()
check("a file printf wrote, one line per word", got == [("gh issue comment", "A text\n\nMore.")], got)
bash_case("git commit -m with printf", "git commit -m \"$(printf 'Fix it\\n\\nBody 100%%.')\"", [(COMMIT, "Fix it\n\nBody 100%.")])
bash_case("printf with a format it does not know", "gh pr comment 5 -b \"$(printf '%5d' 3)\"", [("gh pr comment", None)])
ESCAPED = "Run \\`a - b\\` for \\$5."
for quote, want in (("", "Run `a - b` for $5."), ("'", ESCAPED)):
    bash_case(f"git commit: escapes in a here-doc whose delimiter is <<{quote}EOF{quote}",
              f"git commit -F - <<{quote}EOF{quote}\n{ESCAPED}\nEOF", [(COMMIT, want)])
    bash_case(f"gh: escapes in a here-doc whose delimiter is <<{quote}EOF{quote}",
              f"gh pr create --body \"$(cat <<{quote}EOF{quote}\n{ESCAPED}\nEOF\n)\"", [("gh pr create", want)])

EDIT, API = "dk-comment-edit", "gh api"
got = Projects().bash(f"cat > {F} <<'EOF'\nA text\nEOF").bash(f"dk-comment-edit 123 {F}").texts()
check("dk-comment-edit reads its file", got == [(EDIT, "A text")], got)
bash_case("dk-comment-edit with a file no one wrote", f"~/kit/bin/dk-comment-edit 123 {F}", [(EDIT, None)])
bash_case("dk-comment-edit --help sends nothing", "dk-comment-edit --help", [])
MUTATION = "mutation($s: ID!, $text: String!) { addComment(input: {subjectId: $s, body: $text}) { clientMutationId } }"
for command, want in [
    ("gh api repos/a/b/issues/5/comments -f body='A text' --jq .html_url", ["A text"]),
    ("gh api -X PATCH repos/a/b/pulls/5 -F title=T --raw-field=body='A text'", ["A text"]),
    (f"cat > {F} <<'EOF'\nA text\nEOF\ngh api repos/a/b/pulls -F title=T -F body=@{F}", ["A text"]),
    ("gh api repos/a/b/pulls -F 'body=@-' <<'EOF'\nA text\nEOF", ["A text"]),
    ("gh api repos/a/b/issues/5/comments -f body=@me", ["@me"]),
    (f"gh api repos/a/b/pulls -F body=@{F}.none", [None]),
    ("gh api repos/a/b/pulls/5/reviews --input - <<'EOF'\n"
     '{"event": "COMMENT", "body": "One", "comments": [{"path": "a", "line": 1, "body": "Two"}]}\nEOF', ["One", "Two"]),
    ("gh api repos/a/b/pulls/5/reviews --input none.json", [None]),
    (f"gh api graphql -f query='{MUTATION}' -f s=1 -f text='A text'", ["A text"]),
    ("gh api graphql -f query='mutation { addComment(input: {subjectId: \"1\", body: \"A \\\"text\\\"\"}) { x } }'",
     ['A "text"']),
]:
    bash_case(command, command, [(API, text) for text in want])
for command in ("gh api repos/a/b/issues/5/comments", "gh api -X PATCH repos/a/b/issues/5 -f state=closed",
                "gh api -X POST repos/a/b/labels --input label.json", "gh api graphql -f query='{ viewer { login } }'",
                "gh api -X GET search/issues -f q=x -f body=y"):
    bash_case(f"writes no body: {command}", command, [])

for tool, given, want in [
    ("mcp__t3-code__pull_request_create", {"title": "T", "body": "A text"}, ("host: create a PR", "A text")),
    ("mcp__github__create_pull_request", {"title": "T", "body": "A text"}, ("host: create a PR", "A text")),
    ("mcp__t3-code__pull_request_update", {"number": 5, "ready": True}, ("host: update a PR", "")),
    ("mcp__t3-code__create_issue", {"title": "T", "body": "A text"}, ("host: create an issue", "A text")),
    ("mcp__t3-code__comment_on_issue", {"body": "A text"}, ("host: comment on an issue", "A text")),
    ("mcp__t3-code__pull_request_respond", {"body": "A text", "resolved": True}, ("host: answer a PR review", "A text")),
]:
    got = Projects().call(tool, **given).texts()
    check(f"{tool} {given}", got == [want], got)
got = Projects().call("mcp__t3-code__pull_request_review", verdict="comment", body="One",
                      comments=[{"path": "a", "line": 1, "body": "Two"}]).texts()
check("a review's body and its line comments", got == [("host: review a PR", "One"), ("host: review a PR", "Two")], got)
got = Projects().call("mcp__t3-code__read_issue", key="5").call("mcp__t3-code__send_to_user", message="x").texts()
check("a tool that sends nothing to others", got == [], got)

HOST_COMMENT = "mcp__t3-code__comment_on_issue"
for kind in ("permission-rule", "user-rejected"):  # a hook's deny has the first kind too
    got = Projects().bash("git commit -m Denied", denial=kind).call(HOST_COMMENT, body="Denied", denial=kind) \
        .bash("git commit -m Sent").texts()
    check(f"a call that was denied ({kind}) sent nothing", got == [(COMMIT, "Sent")], got)
got = Projects().bash("git commit -m One", error=True).bash("git commit -m Two", denial="interrupted").texts()
check("a call that failed or was cut off may have sent its text", got == [(COMMIT, "One"), (COMMIT, "Two")], got)
APPEND = "cat >> body.md <<'EOF'\nTwo\nEOF"
file_case("a denied append changed nothing", Projects().call("Write", file_path=F, content="One\n")
          .bash(APPEND, denial="permission-rule").bash(APPEND), "One\nTwo")

p = Projects().bash("git commit -m Before", day="2026-11-30").bash("git commit -m First", day="2026-12-01")
p.bash("git commit -m Last", day="2026-12-02").bash("git commit -m After", day="2026-12-03")
got = p.texts(until="2026-12-02")
check("the window holds both its days", got == [(COMMIT, "First"), (COMMIT, "Last")], got)
p = Projects().bash("git commit -m One", id="a").bash("git commit -m One", id="a", file="-work/resumed.jsonl")
got = p.texts()
check("a call a resumed session repeats counts once", got == [(COMMIT, "One")], got)
p = Projects()
p.add('{"type":"assistant","message":{"content":[{"type":"tool_use"')
p.add({"type": "api-request-blob", "message": {"role": "assistant", "content": [
    {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "git commit -m Copy"}}]}})
p.bash("git commit -m One", file="-work/s1/subagents/agent-1.jsonl")
(p.root / "-work/s1/subagents/agent-1.meta.json").write_text('{"agentType": "general-purpose"}')
got = p.texts()
check("a torn line and an API copy are passed over, a subagent's call is read", got == [(COMMIT, "One")], got)
row = p.rows[0]
check("a row is what --pr-open reads, and names its call", (row["tool_name"], row["tool_input"], row["cwd"],
      row["agent_type"], row["session"], row["id"]) == ("Bash", {"command": "git commit -m One"}, str(WORK),
                                                        "general-purpose", "s1", "toolu_1"), row)

got = Projects().bash("git commit -m One").extract(out=HERE / "extract.jsonl")
check("an extract inside a git checkout is refused", got.returncode == 2 and "customer text" in got.stderr
      and not (HERE / "extract.jsonl").exists(), got)

DASH = "One \u2014 two."


def replay(project, samples=None):
    """(stdout's table rows as {first cell: the other cells}, the samples file's text, the whole stdout)."""
    made = project.extract()
    if made.returncode:
        return {}, "", made.stderr
    samples = samples or project.root.with_suffix(".md")
    run = subprocess.run([sys.executable, "-I", str(HERE / "replay_history.py"), "--unslop", str(project.out), str(samples)],
                         capture_output=True, text=True, timeout=60)
    if run.returncode:
        return {}, "", run.stderr
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in run.stdout.splitlines() if line[:1] == "|"]
    return {first: rest for first, *rest in rows}, samples.read_text(), run.stdout


p = Projects().bash(f"git commit -m '{DASH}'").bash(f"git commit -m '{DASH}'").bash("git commit -m 'The harness \u2014 yes.'")
p.bash("git commit --amend --no-edit").bash("make-message | git commit -F -").bash("gh pr comment 5 -b 'The harness.'")
p.bash("gh issue comment 5 -b 'It is fine.'")
rows, samples, out = replay(p)
check("per channel: calls, read, repeats, not readable, none given, with a denying hit",
      (rows.get("git commit"), rows.get("gh pr comment"), rows.get("gh issue comment")) ==
      (["5", "2", "1", "1", "1", "2"], ["1", "1", "0", "0", "0", "0"], ["1", "1", "0", "0", "0", "0"]), out)
check("a channel with no call has its row of zeros", rows.get("host: update a PR") == ["0"] * 6, out)
check("per rule: level, hits, texts, how many to read, two cells to fill in",
      (rows.get("13 (deny)"), rows.get("26"), rows.get("7")) == (["deny", "2", "2", "2", "", ""], ["hint", "2", "2", "2", "", ""],
                                                          ["deny", "0", "0", "0", "", ""]), out)
check("stdout quotes no text", "harness" not in out and "One" not in out, out)
check("the samples file quotes each hit in its line, with its call", all(x in samples for x in
      ("## Rule 13 (deny)", "One \u2014 two.", "The harness \u2014 yes.", "toolu_1", "git commit")) and "toolu_2" not in samples, samples)
past = samples.partition("# One past command")[2]
check("one past command per channel with a denying hit, with the guard's verdict on it today",
      "## git commit" in past and "The guard today: deny" in past and "gh pr comment" not in past and DASH in past, samples)

SIGNED = "\U0001f916 Generated with [Claude Code](https://claude.com/claude-code)"
p = Projects().bash(f"git commit -m '{DASH}'").bash(f"git commit -m \"$(printf '{DASH}')\"; git commit -m 'Two.'")
p.bash("git commit -m \"$(printf 'A longer message \u2014 in a call of its own.')\"")  # the extract reads printf, the guard does not
past = replay(p)[1].partition("# One past command")[2]
check("the past command is one the guard lets through and that sends one text, where there is one",
      "The guard today: allow" in past and "of its own" in past and "Two." not in past, past)
p = Projects().bash(f"git commit -m '{DASH}'").bash(f"git commit -m \"$(printf '{DASH}')\"")
rows, samples, _ = replay(p)
check("one the guard lets through is found when it repeats a text", "The guard today: allow" in samples
      and rows.get("git commit") == ["2", "1", "1", "0", "0", "1"], samples)
p = Projects().call("mcp__t3-code__pull_request_create", title="T", body=SIGNED)
p.call("mcp__t3-code__pull_request_create", title="T", body=f"A longer body.\n\n{SIGNED}")
past = replay(p)[1].partition("# One past command")[2]
check("a channel whose every call is denied today has the shortest one", "The guard today: deny" in past and "longer" not in past, past)

rows = replay(Projects().bash("git commit -m 'It stops - then it waits.'"))[0]
check("a rule with patterns of two levels has a row for each, and its hint denies nothing",
      (rows.get("13 (deny)"), rows.get("13 (hint)"), rows.get("git commit")) ==
      (["deny", "0", "0", "0", "", ""], ["hint", "1", "1", "1", "", ""], ["1", "1", "0", "0", "0", "0"]), rows)

p = Projects()
for n in range(60):
    p.call("Bash", id=f"id{n}", command=f"git commit -m 'Text {n} \u2014 two.'")
rows, samples, out = replay(p)
check("60 hits: 50 to read", rows.get("13 (deny)") == ["deny", "60", "60", "50", "", ""] and "## Rule 13 (deny): 50 of 60 hits" in samples
      and "\n50. " in samples and "\n51. " not in samples, out)
check("a second run draws the same sample", replay(p)[1] == samples)

GERMAN = "Der Fehler ist behoben, und die Seite zeigt das Harness wieder \u201cAlles gut\u201d an."
rows, samples, out = replay(Projects().bash(f"gh issue comment 5 -b '{GERMAN}'").bash("git commit -m 'It says \u201cno\u201d.'"))
check("rule 19 on German texts has its own row, and denies none of them",
      (rows.get("19"), rows.get("19 (German)"), rows.get("gh issue comment")) ==
      (["deny", "1", "1", "1", "", ""], ["not applied", "1", "1", "1", "", ""], ["1", "1", "0", "0", "0", "0"]), out)
err = replay(Projects().bash("git commit -m One"), HERE / "samples.md")[2]
check("samples inside a git checkout are refused", "customer text" in err and not (HERE / "samples.md").exists(), err)

commands = DIR / "commands.jsonl"
commands.write_text("".join(json.dumps({"cmd": cmd, "cwd": str(WORK)}) + "\n" for cmd in
                            [f"echo {n}" for n in range(120)] + ["git push origin main", "docker system prune"] * 2))


def replay_commands(script, *args):
    return subprocess.run([sys.executable, "-I", str(script), *args, str(commands)], capture_output=True, text=True,
                          timeout=60)


r = replay_commands(HERE / "replay_history.py")
check("commands: every row is counted once, and a denied one is listed with how often it came",
      r.stdout.startswith("{'allow': 120, 'deny': 4}\n") and "\n     2 git push origin main\n" in r.stdout,
      (r.stdout, r.stderr))

clone = DIR / "clone"
for folder in ("plugins/dk-guard/scripts", "tests/hooks"):
    (clone / folder).mkdir(parents=True)
    for f in (HERE.parent.parent / folder).glob("*.py"):
        (clone / folder / f.name).write_bytes(f.read_bytes())
for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"]):
    subprocess.run(["git", "-C", str(clone), *args], check=True)
r = replay_commands(clone / "tests/hooks/replay_history.py", "--base", "HEAD")
check("--base with the same guard: nothing changed", r.stdout == "{'same': 124, 'changed': 0}\n", (r.stdout, r.stderr))
with open(clone / "plugins/dk-guard/scripts/guard-bash.py") as f:
    guard = f.read()
(clone / "plugins/dk-guard/scripts/guard-bash.py").write_text(guard.replace(
    "\ndef main():\n", "\njudge = decide\n\n\ndef decide(cmd, *rest):\n    if cmd == 'echo 9' and COMMENT_CHECK_SECONDS < 60:\n"
    "        return 'deny', 'Out of time.'\n    return {'echo 7': ('deny', 'No seven.'), 'echo 8': ('allow', 'Eight.')}.get(cmd) "
    "or judge(cmd, *rest)\n\n\ndef main():\n", 1))
r = replay_commands(clone / "tests/hooks/replay_history.py", "--base", "HEAD")
check("--base with another guard: the commands whose verdict or reason changed, and none for the time a check had",
      r.stdout == "{'same': 122, 'changed': 2}\n\n[allow -> allow] Eight.… (1)\n     1 echo 8\n"
      "\n[allow -> deny] No seven.… (1)\n     1 echo 7\n", (r.stdout, r.stderr))
r = replay_commands(clone / "tests/hooks/replay_history.py", "--base", "no-such-ref")
check("--base with an unknown ref: a nonzero exit that names it", r.returncode and "--base no-such-ref" in r.stderr, r)

print(f"{len(failures)} failures")
sys.exit(1 if failures else 0)
