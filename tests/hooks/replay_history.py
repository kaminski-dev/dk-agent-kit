#!/usr/bin/env python3
"""Replays past tool calls through a dk-guard hook to spot false positives.

Usage: replay_history.py [--base <ref>] <commands.jsonl>   (lines of {"cwd": ..., "cmd": ..., "background": true|false,
                                             "agent_type": the subagent's type, from its .meta.json, or absent})
       replay_history.py --agent <agent_calls.jsonl>   (lines of {"tool_input": {...}} from Agent tool_use blocks)
       replay_history.py --pr-open <pr_calls.jsonl>   (lines of {"tool_name": "Bash" or an MCP create tool,
                                                       "tool_input": {...}, "cwd": ..., "agent_type": ..., "pr": ...})
       replay_history.py --unslop <calls.jsonl> <samples.md>   (the rows extract_texts.py writes)
The first replays Bash commands through guard-bash's decide(), in as many processes as the machine has cores, at most
8, and prints the same whatever that number is; with --base it also runs the guard of that git ref and lists only the
commands whose verdict or reason changed. The second replays Agent calls through
fork-guard and lists each denial's description with what the fork was handed; the third replays calls that open
a PR, Bash ones through guard-bash and MCP ones through pr-attribution, and lists each one the PR-open comment check
denies with the lines it names. That check reads each checkout's refs and record store today: a PR whose head
has merged since adds nothing over its base, so it passes. The fourth lints the texts past calls sent with dk-unslop.
--unslop prints two tables, which quote no text: per rule the hits and how many of them to read by hand (SAMPLES, 50
unless set), and per channel the texts read, those not readable and those with a hit of a deny-level rule. A text sent
again on the same channel counts as a repeat and is linted once. Rule 19 has a second row for the German texts, where
the lint does not apply it. <samples.md> gets the hits to read, a random sample that is the same in every run over the
same hits, and per channel with a denying hit one such call, with the guard's verdict on it today: the shortest that
sends one text and that the guard lets through, where there is one. It holds customer text, so it is refused inside a
git checkout.
Extract the file from ~/.claude/projects transcripts; it stays out of this repo.
Implicit pushes resolve against each checkout's branch today, not at the time.
"""
import collections
import importlib.util
import json
import os
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "..", "plugins", "dk-guard", "scripts")


def load(script, folder=SCRIPTS):
    spec = importlib.util.spec_from_file_location(script.replace("-", "_"), os.path.join(folder, script + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guards = []
SECONDS_NO_CHECK_REACHES = 600


def load_guards(folders):
    guards[:] = [load("guard-bash", folder) for folder in folders]
    for guard in guards:
        guard.COMMENT_CHECK_SECONDS = SECONDS_NO_CHECK_REACHES


def command_and_verdicts(line):
    row = json.loads(line)
    return row["cmd"], [guard.decide(row["cmd"], row.get("cwd") or os.getcwd(), row.get("background", False),
                                     row.get("agent_type")) for guard in guards]


def judged(path, folders):
    with open(path) as lines, ProcessPoolExecutor(min(8, os.cpu_count() or 1), initializer=load_guards,
                                                  initargs=(folders,)) as pool:
        yield from pool.map(command_and_verdicts, lines, chunksize=50)


def replay_changes(path, base):
    same, changes = 0, collections.defaultdict(collections.Counter)
    with tempfile.TemporaryDirectory() as folder:
        scripts = "plugins/dk-guard/scripts"
        tree = subprocess.run(["git", "-C", os.path.join(HERE, "..", ".."), "archive", base, scripts], capture_output=True)
        if tree.returncode:
            sys.exit(f"replay_history.py: --base {base}: {tree.stderr.decode().strip()}")
        subprocess.run(["tar", "-x", "-C", folder], input=tree.stdout, check=True)
        for cmd, (old, new) in judged(path, [os.path.join(folder, scripts), SCRIPTS]):
            if old == new:
                same += 1
            else:
                changes[old[0], new[0], (new[1] or old[1])[:60]][cmd.splitlines()[0][:150]] += 1

    print({"same": same, "changed": sum(sum(cmds.values()) for cmds in changes.values())})
    for (old, new, reason), cmds in sorted(changes.items()):
        print(f"\n[{old} -> {new}] {reason}… ({sum(cmds.values())})")
        for cmd, n in cmds.most_common(int(os.environ.get("SAMPLES", "6"))):
            print(f"  {n:4} {cmd}")


def replay_bash(path):
    counts, samples = collections.Counter(), collections.defaultdict(collections.Counter)
    for cmd, [(level, reason)] in judged(path, [SCRIPTS]):
        counts[level] += 1
        if level != "allow":
            samples[(level, reason[:60])][cmd.splitlines()[0][:150]] += 1

    print(dict(counts))
    for (level, reason), cmds in sorted(samples.items()):
        print(f"\n[{level}] {reason}… ({sum(cmds.values())})")
        for cmd, n in cmds.most_common(int(os.environ.get("SAMPLES", "6"))):
            print(f"  {n:4} {cmd}")


def replay_agent(path):
    guard = load("fork-guard")
    counts, denials = collections.Counter(), []
    for line in open(path):
        tool_input = json.loads(line).get("tool_input")
        kind = "fork" if isinstance(tool_input, dict) and tool_input.get("subagent_type") == "fork" else "other"
        denied = guard.decide(tool_input) is not None
        counts[f"{kind} {'deny' if denied else 'allow'}"] += 1
        if denied:
            denials.append((str(tool_input.get("description")), " and ".join(guard.handovers(tool_input))))

    print(dict(sorted(counts.items())))
    for description, handed in denials:
        print(f"  deny  {description[:80]}  ({handed})")


def verdict(guard, hook, row):
    """(level, reason) for a call today: a Bash one from guard-bash, a host tool's from pr-attribution."""
    cwd = row.get("cwd") or os.getcwd()
    if row["tool_name"] == "Bash":
        return guard.decide(row["tool_input"].get("command") or "", cwd,
                            row["tool_input"].get("run_in_background") is True, row.get("agent_type"))
    return hook.decide({"tool_name": row["tool_name"], "tool_input": row["tool_input"], "cwd": cwd}) or ("allow", "")


def replay_pr_open(path):
    guard, hook = load("guard-bash"), load("pr-attribution")
    counts, denials = collections.Counter(), []
    for line in open(path):
        row = json.loads(line)
        cwd = row.get("cwd") or os.getcwd()
        reason = verdict(guard, hook, row)[1]
        denied = guard.COMMENT_DENIAL in reason
        counts[f"{'Bash' if row['tool_name'] == 'Bash' else 'MCP'} {'deny' if denied else 'pass'}"] += 1
        if denied:
            denials.append((row.get("pr"), cwd, reason[reason.index(guard.COMMENT_DENIAL):].partition(". Start")[0]))

    print(dict(sorted(counts.items())))
    for pr, cwd, reason in denials:
        print(f"  deny  {pr}  {cwd}\n        {reason}")


GERMAN_QUOTES = "19 (German)"


def line_around(text, hit, width=300):
    """The hit's line, cut to `width` characters around its phrase."""
    line = text.replace("\r\n", "\n").split("\n")[hit.line - 1].strip()
    start = max(0, line.find(hit.phrase.split()[0]) - width // 2)
    return line[start:start + width]


def table(head, rows):
    return "\n".join("| " + " | ".join(map(str, row)) + " |" for row in (head, ["---"] * len(head), *rows))


def replay_unslop(path, samples_path):
    extract, lint = load("extract_texts", HERE), load("unslop")
    try:
        samples_path = extract.private_file(samples_path)
    except extract.argparse.ArgumentTypeError as e:
        sys.exit(f"replay_history.py: {e}")
    channels = {name: collections.Counter() for name in extract.CHANNELS}
    numbers = collections.Counter(rule.number for rule in lint.RULES)

    def name_of(number, level):
        """A rule's row; one with patterns of two levels has a row for each."""
        return str(number) if numbers[number] == 1 else f"{number} ({level})"

    levels = {name_of(rule.number, rule.level): rule.level for rule in lint.RULES}
    hits = {name: [] for name in levels}  # rule: [(row, channel, text, hit)]
    hits[GERMAN_QUOTES] = []
    denied_calls, denying_hits = {}, {}
    for line in open(path, encoding="utf-8"):
        row = json.loads(line)
        for channel, text in ((t["channel"], t["text"]) for t in row["texts"]):
            count = channels[channel]
            count["calls"] += 1
            kind = "unreadable" if text is None else "none" if not text \
                else "repeat" if (channel, text) in denying_hits else "read"
            count[kind] += 1
            if kind == "repeat" and denying_hits[channel, text]:
                denied_calls[channel].append((row, text, denying_hits[channel, text]))
            if kind != "read":
                continue
            found = lint.lint(text)
            denying_hits[channel, text] = [hit for hit in found if hit.level == "deny"]
            for hit in found:
                hits[name_of(hit.rule, hit.level)].append((row, channel, text, hit))
            if lint.language(lint.readable(text)) == "de":
                hits[GERMAN_QUOTES] += [(row, channel, text, hit) for hit in lint.lint(text, lang="en")
                                        if hit.rule == 19]
            if denying := denying_hits[channel, text]:
                count["denied"] += 1
                denied_calls.setdefault(channel, []).append((row, text, denying))

    size, rules, drawn = int(os.environ.get("SAMPLES", "50")), [], []
    applied = any(rule.number == 19 and rule.languages == "all" for rule in lint.RULES)
    levels[GERMAN_QUOTES] = levels["19"] if applied else "not applied"
    for rule in sorted(hits, key=lambda r: (int(r.split()[0]), r)):
        sample = random.Random(rule).sample(hits[rule], min(size, len(hits[rule])))
        texts = {(channel, text) for _, channel, text, _ in hits[rule]}
        rules.append((rule, levels[rule], len(hits[rule]), len(texts), len(sample), "", ""))
        drawn.append((rule, sample))
    print(table(("Rule", "Level", "Hits", "Texts", "Read by hand", "Wrong", "Level that follows"), rules), end="\n\n")
    print(table(("Channel", "Texts sent", "Read", "Repeats", "Not readable", "None given", "With a denying hit"), [
        (name, *(count[k] for k in ("calls", "read", "repeat", "unreadable", "none", "denied")))
        for name, count in channels.items()]))

    guard, hook = load("guard-bash"), load("pr-attribution")
    with open(samples_path, "w", encoding="utf-8") as out:
        for rule, sample in drawn:
            print(f"## Rule {rule}: {len(sample)} of {len(hits[rule])} hits\n", file=out)
            for n, (row, channel, text, hit) in enumerate(sample, 1):
                print(f"{n}. `{hit.phrase}` ({channel}, {row['id']}, line {hit.line})\n"
                      f"   {line_around(text, hit)}", file=out)
            print(file=out)
        print("# One past command per channel with a denying hit\n", file=out)
        for channel, calls in denied_calls.items():
            calls.sort(key=lambda call: (len(call[0]["texts"]), len(json.dumps(call[0]["tool_input"]))))
            judged = ((call, verdict(guard, hook, call[0])) for call in calls)
            (row, text, denying), (level, reason) = next(
                (x for x in judged if x[1][0] != "deny"), None) or (calls[0], verdict(guard, hook, calls[0][0]))
            print(f"## {channel}\n\nCall {row['id']} of session {row['session']}, {row['ts']}, in {row['cwd']}\n"
                  f"The guard today: {level} {reason}\nDenying hits: "
                  + ", ".join(f"rule {hit.rule} `{hit.phrase}`" for hit in denying)
                  + f"\n\n{row['tool_input'].get('command') or json.dumps(row['tool_input'], ensure_ascii=False)}\n"
                  + f"\nIts text:\n\n{text}\n", file=out)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--agent"]:
        replay_agent(sys.argv[2])
    elif sys.argv[1:2] == ["--pr-open"]:
        replay_pr_open(sys.argv[2])
    elif sys.argv[1:2] == ["--unslop"] and len(sys.argv) == 4:
        replay_unslop(sys.argv[2], sys.argv[3])
    elif sys.argv[1:2] == ["--base"] and len(sys.argv) == 4:
        replay_changes(sys.argv[3], sys.argv[2])
    else:
        replay_bash(sys.argv[1])
