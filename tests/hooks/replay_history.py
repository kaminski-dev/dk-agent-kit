#!/usr/bin/env python3
"""Replays past tool calls through a dk-guard hook to spot false positives.

Usage: replay_history.py <commands.jsonl>   (lines of {"cwd": ..., "cmd": ..., "background": true|false,
                                             "agent_type": the subagent's type, from its .meta.json, or absent})
       replay_history.py --agent <agent_calls.jsonl>   (lines of {"tool_input": {...}} from Agent tool_use blocks)
       replay_history.py --pr-open <pr_calls.jsonl>   (lines of {"tool_name": "Bash" or an MCP create tool,
                                                       "tool_input": {...}, "cwd": ..., "agent_type": ..., "pr": ...})
The first replays Bash commands through guard-bash's decide(); the second replays Agent calls through
fork-guard and lists each denial's description with what the fork was handed; the third replays calls that open
a PR, Bash ones through guard-bash and MCP ones through pr-attribution, and lists each one the PR-open comment check
denies with the lines it names. That check reads each checkout's refs and record store today: a PR whose head
has merged since adds nothing over its base, so it passes.
Extract the file from ~/.claude/projects transcripts; it stays out of this repo.
Implicit pushes resolve against each checkout's branch today, not at the time.
"""
import collections
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load(script):
    spec = importlib.util.spec_from_file_location(
        script.replace("-", "_"), os.path.join(HERE, "..", "..", "plugins", "dk-guard", "scripts", script + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def replay_bash(path):
    guard = load("guard-bash")
    counts, samples = collections.Counter(), collections.defaultdict(collections.Counter)
    for line in open(path):
        row = json.loads(line)
        level, reason = guard.decide(row["cmd"], row.get("cwd") or os.getcwd(), row.get("background", False),
                                     row.get("agent_type"))
        counts[level] += 1
        if level != "allow":
            samples[(level, reason[:60])][row["cmd"].splitlines()[0][:150]] += 1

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


def replay_pr_open(path):
    guard, hook = load("guard-bash"), load("pr-attribution")
    counts, denials = collections.Counter(), []
    for line in open(path):
        row = json.loads(line)
        cwd = row.get("cwd") or os.getcwd()
        if row["tool_name"] == "Bash":
            level, reason = guard.decide(row["tool_input"].get("command") or "", cwd,
                                         row["tool_input"].get("run_in_background") is True, row.get("agent_type"))
        else:
            reason = hook.decide({"tool_name": row["tool_name"], "tool_input": row["tool_input"], "cwd": cwd}) or ""
        denied = guard.COMMENT_DENIAL in reason
        counts[f"{'Bash' if row['tool_name'] == 'Bash' else 'MCP'} {'deny' if denied else 'pass'}"] += 1
        if denied:
            denials.append((row.get("pr"), cwd, reason[reason.index(guard.COMMENT_DENIAL):].partition(". Start")[0]))

    print(dict(sorted(counts.items())))
    for pr, cwd, reason in denials:
        print(f"  deny  {pr}  {cwd}\n        {reason}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--agent"]:
        replay_agent(sys.argv[2])
    elif sys.argv[1:2] == ["--pr-open"]:
        replay_pr_open(sys.argv[2])
    else:
        replay_bash(sys.argv[1])
