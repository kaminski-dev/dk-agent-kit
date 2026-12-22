#!/usr/bin/env python3
"""Extracts the calls of past sessions that sent text to other people, for `replay_history.py --unslop`.

Usage: extract_texts.py SINCE UNTIL OUT.jsonl [--projects-dir DIR]

SINCE and UNTIL are ISO dates, both inclusive, compared with each call's UTC timestamp. Reads every transcript under
DIR (default ~/.claude/projects), subagents' included, and counts a call once by its id. One line per call:

  {"id", "ts", "session", "cwd", "agent_type", "tool_name", "tool_input", "texts": [{"channel", "text"}, ...]}

A body file is read as it was at the call: from the session's own Write, Edit and here-docs, or from disk when the file
has not changed since. A text is null when it cannot be read, and "" when the call gives none (`git commit --amend --no-edit`, a label edit).
A `$NAME` or `$()` the call does not tell stays in a text as it is; a text that is nothing else cannot be read.

OUT holds customer text: it is refused inside a git checkout. Prints the texts per channel.
"""
import argparse
import collections
import datetime
import importlib.util
import json
import os
import pathlib
import re
import sys

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent.parent / "plugins" / "dk-guard" / "scripts"
sys.dont_write_bytecode = True
SPEC = importlib.util.spec_from_file_location("guard_bash", SCRIPTS / "guard-bash.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)

COMMIT = "git commit"
GH = {("pr", "create"): "gh pr create", ("pr", "new"): "gh pr create", ("pr", "edit"): "gh pr edit",
      ("issue", "create"): "gh issue create", ("issue", "new"): "gh issue create", ("issue", "edit"): "gh issue edit",
      ("issue", "comment"): "gh issue comment", ("pr", "comment"): "gh pr comment", ("pr", "review"): "gh pr review"}
SENDERS = r"(?:[^\s;&|()<>'\"]*/)?(?:git|gh)"
EXPANSION = re.compile(r"\$(?:\(\)|\w+|\{\w+\})")
ERROR = re.compile(r'"is_error":\s*true')
HOME = re.compile(r"/(?:home|Users)/[^/]+|/root(?=/|$)")
# What a command that names a file may do to it, beside a redirection.
CHANGES_FILES = {"mv", "cp", "tee", "rm", "ln", "truncate", "dd", "rsync"}
IN_PLACE = re.compile(r"-[A-Za-z]*i.*|--in-place.*", re.S)
SCRIPT_WRITES = re.compile(r"\bwrite|['\"][wa]b?\+?['\"]|\brename|\breplace\(\s*['\"]?/")
read_from_disk = guard.read_body_file


class Files:
    """The files a session wrote, as they were at each of its calls. A command that may have changed a file in a way
    its words do not tell leaves the file unknown."""

    def __init__(self):
        self.known = {}  # path: (its text or None, when it was written)

    def write(self, path, text, when):
        self.known[os.path.normpath(path)] = text, when

    def edit(self, path, given, when):
        text, old, new = self.read(path, when), given.get("old_string"), given.get("new_string")
        if text is None or not old or not isinstance(new, str) or old not in text:
            return self.write(path, None, when)
        self.write(path, text.replace(old, new, -1 if given.get("replace_all") else 1), when)

    def read(self, path, when):
        """A file's text at that time, or None. The file on disk counts when nothing has written it since the call,
        nor the session after it."""
        text, written = self.known.get(path, (None, 0))
        try:
            if written <= os.path.getmtime(path) <= when:
                return read_from_disk(path) or None
        except OSError:
            pass
        return text

    def follow(self, seg, words, walk, when):
        """Take in what one command of a Bash call does to files."""
        writes = {}
        guard.note_writes(writes, walk, seg)
        for path, ((op, _, _), *_) in writes.items():
            text = guard.printed_heredoc(seg)
            before = "" if op in guard.TRUNCATES else self.read(path, when)
            self.write(path, None if None in (text, before) else before + text + "\n", when)
        program = os.path.basename(words[0]) if words else ""
        said = "\n".join([*words[1:], *seg.heredoc_bodies])
        if program in CHANGES_FILES or program in ("sed", "gsed", "perl") and any(map(IN_PLACE.fullmatch, words[1:])) \
                or re.fullmatch(r"python[\d.]*|node|ruby|perl", program) and SCRIPT_WRITES.search(said):
            for path in self.known:
                if os.path.basename(path) in said:
                    self.write(path, None, when)


def channel(words):
    """The channel a command's words send text on, or None."""
    if os.path.basename(words[0]) == "git":
        return COMMIT if guard.git_subcommand(words, None)[0][:1] == ["commit"] else None
    args = guard.gh_args(words) or []
    return None if {"-h", "--help"} & set(args) else GH.get(tuple(args[:2]))


def readable(text):
    text = text and text.rstrip("\n")
    return text if not text or EXPANSION.sub("", text).strip() else None


class BashCall:
    """One Bash call, read command by command: the guard's Walk follows its directory and variables, `files` what it
    does to files."""

    def __init__(self, cwd, files, when):
        self.walk, self.files, self.when = guard.Walk(cwd), files, when
        self.piped = {}  # the id of a command a pipe feeds: what it reads, when that is known

    def read(self, name, seg):
        return self.files.read(self.walk.guess(name, seg), self.when)

    def printed(self, seg):
        """What a `cat` of one here-doc or one file prints, or `$(<file)`; None for any other command."""
        if seg.words == ["cat"] and len(seg.heredoc_bodies) == 1:
            return seg.heredoc_bodies[0]
        names = seg.words[1:] if seg.words[:1] == ["cat"] else [t for op, t in seg.redirects if op == "<" and not seg.words]
        return self.read(names[0], seg) if len(names) == 1 else None

    def filled(self, seg):
        """The segment's words with the call's variables and each `$(cat ...)` filled in."""
        subs, words = iter(seg.subs), []
        for word in seg.words:
            first, *rest = word.split("$()")
            text = self.walk.resolve(first, seg)[0]
            for part in rest:
                sub = next(subs, None)
                printed = self.printed(sub[0]) if sub and len(sub) == 1 else None
                text += ("$()" if printed is None else printed.rstrip("\n")) + self.walk.resolve(part, seg)[0]
            words.append(text)
        return words

    def stdin(self, seg):
        if seg.heredoc_bodies:
            return seg.heredoc_bodies[-1]
        for op, target in seg.redirects:
            if op == "<":
                return self.read(target, seg)
        return self.piped.get(id(seg))

    def body(self, args, seg):
        """The body a gh command's words after its subcommand give: "" for none, None for one that cannot be read."""
        bodies, files = guard.body_options(args)
        if files:
            return self.stdin(seg) if files[-1][0] == "-" else self.read(files[-1][0], seg)
        return bodies[-1] if bodies else ""

    def texts(self, segs, commits):
        for seg in segs:
            filled = self.filled(seg)
            words = self.walk.follow(seg)
            for name, op, value in guard.assignments(filled):
                if op == "=":
                    self.walk.values[name] = value, self.walk.values.get(name, (None, None))[1]
            if seg.pipe_to is not None:
                self.piped[id(seg.pipe_to)] = self.printed(seg)
            name = channel(words) if words else None
            if name == COMMIT:
                commit = next(commits)
                given = any(guard.commit_message_options(guard.git_subcommand(words, None)[0][1:]))
                yield name, readable(commit.message) if given else ""
            elif name:
                args = guard.gh_args(guard.command_words(filled)[1])[2:]
                if name == "gh pr review":  # -a and -r, --approve and --request-changes, take no value there
                    args = [w for w in args if w not in ("-a", "-r")]
                yield name, readable(self.body(args, seg))
            self.files.follow(seg, words, self.walk, self.when)


def bash_texts(cmd, cwd, files, when):
    """(channel, text) for each command of a Bash call that sends text; `files` takes in what the call writes."""
    segs = guard.split(cmd)
    if segs is None:
        for _, words in guard.segments(guard.strip_heredocs(cmd), SENDERS):
            if words and channel(words):
                yield channel(words), None
        return
    guard.read_body_file = lambda path: files.read(path, when) or ""  # commit_messages reads a -F file with it
    yield from BashCall(cwd, files, when).texts(segs, guard.commit_messages(segs, cwd))


def calls(paths):
    """Each tool call of one session's transcripts, its subagents' included, in the order they were made, as
    (record, tool_use block, the subagent's type or None, whether it failed)."""
    found, failed = [], set()
    for path in paths:
        meta, agent = path.with_suffix(".meta.json"), None
        if meta.exists():
            agent = json.loads(meta.read_text()).get("agentType")
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                error = ERROR.search(line)
                if '"tool_use"' not in line and not error:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue  # a torn line, as a killed session leaves at the end
                # an `api-request-blob` repeats a call without its time and directory
                if record.get("type") not in ("assistant", "user") or not record.get("timestamp"):
                    continue
                content = (record.get("message") or {}).get("content")
                for block in content if isinstance(content, list) else []:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
                        found.append((record, block, agent))
                    elif block.get("type") == "tool_result" and block.get("is_error"):
                        failed.add(block.get("tool_use_id"))
    found.sort(key=lambda call: call[0]["timestamp"])
    return [(record, block, agent, block.get("id") in failed) for record, block, agent in found]


def session_texts(paths):
    """(record, block, agent type, [(channel, text)]) for each call of a session that sends text."""
    files = Files()
    for record, block, agent, failed in calls(paths):
        name, given, cwd = block["name"], block["input"], record.get("cwd") or "/"
        when = datetime.datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00")).timestamp()
        if home := HOME.match(cwd):
            os.environ["HOME"] = home[0]  # the session's `~`, which may be another machine's
        texts = []
        if name == "Bash" and isinstance(given.get("command"), str):
            texts = list(bash_texts(given["command"], cwd, files, when))
        elif name in ("Write", "Edit") and not failed and isinstance(given.get("file_path"), str):
            if name == "Edit":
                files.edit(given["file_path"], given, when)
            elif isinstance(given.get("content"), str):
                files.write(given["file_path"], given["content"], when)
        if texts:
            yield record, block, agent, texts


def iso_date(value):
    try:
        return datetime.date.fromisoformat(value).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an ISO date: {value!r}")


def private_file(value):
    """A path for customer text, refused inside a git checkout."""
    path = pathlib.Path(value).resolve()
    if any((parent / ".git").exists() for parent in path.parents):
        raise argparse.ArgumentTypeError(f"{path} is inside a git checkout, and the file holds customer text")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 2)[2],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("since", metavar="SINCE", type=iso_date, help="first day, YYYY-MM-DD")
    parser.add_argument("until", metavar="UNTIL", type=iso_date, help="last day, YYYY-MM-DD")
    parser.add_argument("out", metavar="OUT.jsonl", type=private_file)
    parser.add_argument("--projects-dir", default=os.path.expanduser("~/.claude/projects"), type=pathlib.Path)
    args = parser.parse_args()

    sessions = collections.defaultdict(list)
    for path in sorted(args.projects_dir.rglob("*.jsonl")):
        sessions[str(path).partition("/subagents/")[0].removesuffix(".jsonl")].append(path)
    if not sessions:
        sys.exit(f"no transcript under {args.projects_dir}")
    seen, counts, written = set(), collections.defaultdict(collections.Counter), 0
    with open(args.out, "w", encoding="utf-8") as out:
        for paths in sessions.values():
            for record, block, agent, texts in session_texts(paths):
                if not args.since <= record["timestamp"][:10] <= args.until or block.get("id") in seen:
                    continue
                seen.add(block.get("id"))
                written += 1
                for channel_name, text in texts:
                    counts[channel_name]["not readable" if text is None else "read" if text else "none given"] += 1
                out.write(json.dumps({
                    "id": block.get("id"), "ts": record["timestamp"], "session": record.get("sessionId"),
                    "cwd": record.get("cwd"), "agent_type": agent, "tool_name": block["name"],
                    "tool_input": block["input"],
                    "texts": [{"channel": c, "text": t} for c, t in texts]}, ensure_ascii=False) + "\n")
    print(f"{sum(map(len, sessions.values()))} transcripts, {written} calls that send text")
    for name, count in sorted(counts.items()):
        print(f"  {name}: {count['read']} read, {count['not readable']} not readable, {count['none given']} none given")


if __name__ == "__main__":
    main()
