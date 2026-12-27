#!/usr/bin/env python3
"""Runs the kit's checks: every one, or those a change since a base ref needs.

    python3 -I tests/run.py                  every check
    python3 -I tests/run.py origin/main      the checks mapped to the paths changed since origin/main, plus the
                                             always-on ones (each under two seconds)
    python3 -I tests/run.py --list <base>    print what <base> selects, run nothing

The changed paths are those committed since the merge base with <base>, plus staged, unstaged and untracked ones.
A changed path no check maps and UNCHECKED does not list runs every check, so the map fails closed;
tests/test_run.py fails on a check file the map does not name. Each check prints its seconds, a failing one its output, and the run exits 1 when any fails.
DK_CHECK_JOBS checks run at once (default 2, 1 runs them in turn), and each prints when it ends.
"""
import fnmatch
import os
import pathlib
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Check:
    """A check: its name (the test file, which runs it), the paths it reads (fnmatch patterns, where `*` also crosses
    `/`), and whether it is always-on because it takes under two seconds."""

    def __init__(self, name, reads=(), fast=False, cmd=None):
        self.name, self.fast = name, fast
        self.reads = [name, *reads]
        if cmd is None:
            cmd = [sys.executable, "-I", name] if name.endswith(".py") else ["bash", name]
        self.cmd = cmd

    def maps(self, path):
        return any(fnmatch.fnmatchcase(path, pattern) for pattern in self.reads)


HOOKS = "plugins/dk-guard/scripts/"
HOOKS_JSON = "plugins/dk-guard/hooks/hooks.json"
BIN = "plugins/dk-guard/bin/"
SKILLS = "plugins/dk/skills/"
SKILL_LIB = "tests/skills/_skills.py"
AWAITING = "tests/fixtures/awaiting_verification.json"


def skill(name, *reads):
    """The prose checks of one skill, in tests/skills/test_<name>.py."""
    return Check(f"tests/skills/test_{name}.py", [SKILL_LIB, f"{SKILLS}{name}/*", *reads], fast=True)


CHECKS = [
    # Its process cases run the command hooks.json names.
    Check("tests/hooks/test_guard_bash.py", [HOOKS + "guard-bash.py", HOOKS + "outgoing-text.py",
                                             HOOKS + "unslop.py", "tests/hooks/guard_bash_cases.json", HOOKS_JSON]),
    # It starts the guard as the hook does and counts what the start costs (#197).
    Check("tests/hooks/test_guard_start.py", [HOOKS + "guard-bash.py", HOOKS + "outgoing-text.py", HOOKS + "unslop.py"],
          fast=True),
    # It breaks the lint of outgoing texts on purpose, in copies of the scripts (#274).
    Check("tests/hooks/test_outgoing_text.py", [HOOKS + "outgoing-text.py", HOOKS + "unslop.py", HOOKS + "guard-bash.py",
                                                HOOKS + "guard-bash-cached.py", HOOKS + "pr-attribution.py"]),
    Check("tests/hooks/test_hook_start.py", [HOOKS_JSON, HOOKS + "find-python.sh", HOOKS + "guard-bash-cached.py"]),
    # It runs the extract and the replay of past texts on synthetic transcripts (#272).
    Check("tests/hooks/test_replay_unslop.py", ["tests/hooks/extract_texts.py", "tests/hooks/replay_history.py",
                                                HOOKS + "guard-bash.py", HOOKS + "pr-attribution.py", HOOKS + "unslop.py",
                                                HOOKS + "outgoing-text.py"]),
    # It loads the guard, runs dk-gate, and reads its matcher from hooks.json.
    Check("tests/hooks/test_push_gate.py", [HOOKS + "push-gate.py", HOOKS + "guard-bash.py", HOOKS + "gate.py",
                                            BIN + "dk-gate", HOOKS_JSON]),
    Check("tests/hooks/test_draft_lint.py", [HOOKS + "draft-lint.py", HOOKS + "outgoing-text.py", HOOKS + "unslop.py",
                                             HOOKS + "guard-bash.py", HOOKS_JSON]),
    Check("tests/hooks/test_require_worktree.py", [HOOKS + "require-worktree.py", HOOKS + "draft-lint.py"], fast=True),
    # It also runs dk:post-deploy-check's `due` on the fixture issues both read (#227), and bootstrap.sh, whose
    # merge of the settings fragment the setup line repeats (#282).
    Check("tests/hooks/test_session_baseline.py", [HOOKS + "session-baseline.py", SKILLS + "post-deploy-check/due",
                                                   AWAITING, BIN + "dk-runs", "bootstrap.sh", "settings/*",
                                                   HOOKS_JSON]),
    Check("tests/hooks/test_fork_guard.py", [HOOKS + "fork-guard.py"]),
    # It loads the guard, whose test of the body text it shares, and reads its matcher from hooks.json.
    Check("tests/hooks/test_pr_attribution.py", [HOOKS + "pr-attribution.py", HOOKS + "guard-bash.py", HOOKS_JSON,
                                                 HOOKS + "outgoing-text.py", HOOKS + "unslop.py"]),
    Check("tests/test_skills.py", [SKILL_LIB, "plugins/dk/*.md", SKILLS + "*", "README.md", "upstream/UPSTREAM.md",
                                   "THIRD_PARTY/*", BIN + "dk-gc", HOOKS + "session-baseline.py",
                                   "docs/agents/issue-tracker.md"], fast=True),
    skill("batch-pr"),
    skill("code-review", "plugins/dk/agents/*", SKILLS + "issue-flow/ready-gate.md", SKILLS + "verify/SKILL.md"),
    skill("diagnosing-bugs"),
    skill("handoff"),
    skill("implement"),
    skill("implement-spec", "plugins/dk/evals/_fixture/bin/gh"),
    skill("issue-flow"),
    skill("modernize"),
    skill("ordering-check", "README.md"),
    skill("post-deploy-check", HOOKS + "session-baseline.py", SKILLS + "issue-flow/after-merge.md"),
    skill("pr", SKILLS + "to-spec/*", SKILLS + "research-codebase/*"),
    skill("research"),
    skill("retro"),
    skill("setup"),
    skill("suite-score"),
    skill("to-spec"),
    skill("to-tickets"),
    skill("triage"),
    skill("verify"),
    skill("unslop"),
    skill("verify-doc-check", BIN + "dk-runs"),
    # It also reads every SKILL.md's disable-model-invocation line, and grades briefs on those of the skills
    # below; another skill that changes that line alone runs it in CI only.
    Check("tests/test_evals.py", ["tests/evals/*", "plugins/dk/evals/*", SKILLS + "issue-flow/*",
                                  *(SKILLS + f"{s}/SKILL.md" for s in ("tdd", "verify", "code-review", "pr")),
                                  SKILLS + "triage/ready.py", SKILLS + "setup/issue-tracker.md",
                                  # The searches and label lists it runs as written (#337).
                                  *(SKILLS + f"{s}/SKILL.md" for s in ("modernize", "setup", "to-tickets")),
                                  "docs/agents/issue-tracker.md"]),
    Check("tests/test_eval_build_home.py", ["plugins/dk/evals/_fixture/*"], fast=True),
    # It loads the guard, which holds a copy of tier's stored-row section reading and base choice (#251).
    Check("tests/test_tier.py", [SKILLS + "code-review/tier", SKILLS + "setup/workflow-parameters.md",
                                 HOOKS + "guard-bash.py"]),
    # It imports tier for what a test file is.
    Check("tests/test_suite_score.py", [SKILLS + "suite-score/suite-score", SKILLS + "code-review/tier",
                                        "tests/fixtures/suite_score/*"]),
    Check("tests/test_retro_extract.py", [SKILLS + "retro/extract.py"], fast=True),
    Check("tests/test_probe.py", [SKILLS + "writing-for-agents/probe"]),
    Check("tests/test_post_deploy_due.py", [SKILLS + "post-deploy-check/due", AWAITING], fast=True),
    # It runs dk-comment-review for the comment lines that hold ready (#263).
    Check("tests/test_pr_wait.py", [SKILLS + "issue-flow/pr-wait", HOOKS + "comment-review.py",
                                    BIN + "dk-comment-review"]),
    Check("tests/test_repo_owner.py", [SKILLS + "issue-flow/repo-owner", "plugins/dk/evals/_fixture/bin/gh"]),
    # review-notes reads the remotes and a fork's parent through repo-owner.
    Check("tests/test_review_notes.py", [SKILLS + "code-review/review-notes", SKILLS + "issue-flow/repo-owner",
                                         "plugins/dk/evals/_fixture/bin/gh"]),
    Check("tests/test_batch_pr.py", [SKILLS + "batch-pr/*.py", "plugins/dk/evals/_fixture/bin/gh"]),
    # tests/_lib.py, which the script and hook tests share, is mapped nowhere, so a change to it runs every check.
    Check("tests/test_lib.py", fast=True),
    Check("tests/test_run.py", ["tests/run.py", "AGENTS.md", "README.md", ".github/workflows/test.yml"], fast=True),
    Check("tests/test_bootstrap.sh", ["bootstrap.sh", "settings/*"]),
    Check("tests/test_dk_gate.py", [HOOKS + "gate.py", BIN + "dk-gate", HOOKS + "push-gate.py"]),
    Check("tests/test_dk_pg.sh", [BIN + "dk-pg"]),
    Check("tests/test_dk_gc.sh", [BIN + "dk-gc"]),
    Check("tests/test_dk_assets.sh", [BIN + "dk-assets"], fast=True),
    Check("tests/test_dk_runs.py", [BIN + "dk-runs"], fast=True),
    Check("tests/test_dk_comment_review.py", [HOOKS + "comment-review.py", BIN + "dk-comment-review"]),
    # It compares the command's test-file definition with tier's.
    Check("tests/test_dk_testlint.py", [BIN + "dk-testlint", SKILLS + "code-review/tier", "README.md"]),
    Check("tests/test_dk_unslop.py", [HOOKS + "unslop.py", BIN + "dk-unslop"]),
    Check("tests/test_tla_toolchain.sh", [SKILLS + "ordering-check/tla-toolchain"]),
    Check("tests/test_dk_comment_edit.py", [BIN + "dk-comment-edit", "plugins/dk/evals/_fixture/bin/gh",
                                            SKILLS + "issue-flow/pr-wait", "tests/fixtures/product_ask_rules.json"]),
    Check("tests/test_sync.sh", ["upstream/sync.sh"]),
    # It fails on any warning but the missing `version`, left out so installs track commits.
    Check("tests/test_plugin_validate.py", [".claude-plugin/*", "plugins/*/.claude-plugin/*", "plugins/*/hooks/*",
                                            SKILLS + "*/SKILL.md", "plugins/dk/agents/*"], fast=True),
    # The rules a diff or a listing holds: it reads the paths changed since origin/main, whatever they are.
    Check("tests/test_repo_rules.py", ["tests/run.py", "upstream/UPSTREAM.md", "README.md"], fast=True),
]

# Paths no check reads; they still run the always-on set.
UNCHECKED = ["CLAUDE.md", "LICENSE", ".out-of-scope/*", "docs/agents/triage-labels.md",
             "docs/agents/workflow.md"]


def unmapped(paths):
    return [p for p in paths
            if not any(c.maps(p) for c in CHECKS) and not any(fnmatch.fnmatchcase(p, u) for u in UNCHECKED)]


def select(paths):
    """The checks the changed paths need: every check when one path maps to none, else the always-on ones and
    those that read a changed path."""
    if unmapped(paths):
        return list(CHECKS)
    return [c for c in CHECKS if c.fast or any(c.maps(p) for p in paths)]


def git(cwd, *args):
    out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"run.py: git {' '.join(args)}: {out.stderr.strip()}")
    return out.stdout


def changed(base, cwd=ROOT, deleted=True):
    """Repo-relative paths changed since the merge base of base and HEAD: committed, staged, unstaged, untracked.
    With deleted=False, only those where the index or the working tree holds a changed or new file."""
    merge_base = git(cwd, "merge-base", base, "HEAD").strip()
    names = ["--name-only", "--no-renames", "-z"] + ([] if deleted else ["--diff-filter=d"])
    diff = git(cwd, "diff", *names, merge_base, "--")
    staged = git(cwd, "diff", "--cached", *names, merge_base, "--")
    untracked = git(cwd, "ls-files", "--others", "--exclude-standard", "-z")
    return sorted({p for p in (diff + staged + untracked).split("\0") if p})


def jobs():
    value = os.environ.get("DK_CHECK_JOBS", "2")
    if not (value.isascii() and value.isdigit() and int(value) > 0):
        sys.exit(f"run.py: DK_CHECK_JOBS must be a positive whole number, not {value!r}")
    return int(value)


def run_one(check, cwd):
    began = time.monotonic()
    try:
        proc = subprocess.run(check.cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              errors="replace")
        ok, output = proc.returncode == 0, proc.stdout
    except OSError as e:
        ok, output = False, f"{check.cmd[0]}: {e}\n"
    return ok, time.monotonic() - began, output


def run(checks, out=sys.stdout, cwd=ROOT):
    failed, start, pool = [], time.monotonic(), ThreadPoolExecutor(jobs())
    try:
        started = {pool.submit(run_one, c, cwd): c for c in checks}
        for future in as_completed(started):
            name, (ok, seconds, output) = started[future].name, future.result()
            print(f"{'PASS' if ok else 'FAIL'} {seconds:6.1f}s  {name}", file=out, flush=True)
            if not ok:
                failed.append(name)
                print("".join(f"    {line}\n" for line in output.splitlines()[-80:]), end="", file=out, flush=True)
    finally:
        pool.shutdown(cancel_futures=True)
    print(f"{len(checks) - len(failed)}/{len(checks)} passed in {time.monotonic() - start:.1f}s"
          + (f"; failed: {', '.join(failed)}" if failed else ""), file=out, flush=True)
    return 1 if failed else 0


def main(argv):
    listing = "--list" in argv
    args = [a for a in argv if a != "--list"]
    if len(args) > 1 or any(a.startswith("-") for a in args):
        sys.exit(__doc__)
    if not args:
        checks = list(CHECKS)
    else:
        paths = changed(args[0])
        missing = unmapped(paths)
        checks = select(paths)
        note = (f"no check maps {', '.join(missing)}, so every check runs" if missing
                else f"{len(checks)} of {len(CHECKS)} checks for {len(paths)} paths changed since {args[0]}")
        print(note, file=sys.stderr, flush=True)
    if listing:
        print("\n".join(c.name for c in checks))
        return 0
    os.chdir(ROOT)
    return run(checks)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
