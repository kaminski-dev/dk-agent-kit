#!/usr/bin/env python3
"""dk-guard SessionStart hook: where this session stands, in at most 15 lines.

Repo and branch, whether the session is in a linked worktree or the primary
checkout, uncommitted changes, the open PR for the branch, the labels of the
issue the branch names (`<type>/<issue>-<slug>`), the dk-pg databases
running for that issue, and, from 5 linked worktrees on, their count and the
dk-gc command that lists this repo's finished ones (git only: `dk-gc --dry-run`
asks GitHub about every branch and takes longer than the hook may). It also names
the open `awaiting-verification` issues whose post-deploy check is overdue: the
last `Due: <UTC timestamp>` line in an issue's comments has passed and no
`## Post-deploy check: <verdict>` came at or after it (the form dk:post-deploy-check
reads with its `due` script), and the monthly runs more than 35 days old, or
never recorded, in a repo that has what they read: dk:retro with dk set up
(`docs/agents/workflow.md`) and sessions under the Claude config's `projects/`,
dk:verify-doc-check with a `docs/agents/verify.md` (from the run record that
`dk-runs` writes and prints), and what `bootstrap.sh --apply` would still write on
this machine: a zsh alias list that does not exist, or a key or entry of the
settings fragment. The last line says when the kit checkout the plugin runs from
lacks commits of its origin/main, as last fetched, and starts a fetch it does not
wait for when that was over an hour ago. The list of changed files shrinks to keep
the whole baseline inside its 15 lines. Claude Code
adds the output to the session's context. Outside a git repo it prints
nothing. gh and docker are asked with a short timeout and left out when they
fail; any other error prints nothing (fails open).
"""
import json
import os
import pwd
import re
import shlex
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

MAX_LINES = 15
MAX_FILES = 5
MAX_DBS = 3
MAX_CHARS = 200
MIN_WORKTREES = 5
ISSUE = re.compile(r"^[^/]+/(\d+)(?:-|$)")
DEFAULT_TIMEOUT = 5.0
# The fixed due-date form and the verdict heading, as dk:post-deploy-check writes them; its `due` script reads the same.
DUE_LINE = re.compile(r"^Due: (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z)[ \t\r]*$", re.M)
VERDICT = re.compile(r"^## Post-deploy check: (?:Pass|Shipped but not exercised|Regressed|Broken check|"
                     r"Waiting on the maintainer)\b", re.M)
MAX_OVERDUE = 8
# dk-runs writes the run record and names a repo the same way.
REPO_URL = re.compile(r"[:/]([^/:]+/[^/:]+?)(?:\.git)?/*$")
MONTHLY_DAYS = 35
DAY = timedelta(days=1)
MAX_MISSING = 3
FETCH_AGE = 3600
# These name the session's repository to git, and win over `-C`.
REPO_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX")
# The kit checkout when the plugin runs from one: scripts/, dk-guard/, plugins/, checkout.
KIT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))


def timeout():
    """Seconds each git, gh or docker call gets; the gh and docker calls run side by side, inside the hook's timeout."""
    try:
        value = float(os.environ.get("DK_BASELINE_TIMEOUT", DEFAULT_TIMEOUT))
    except ValueError:
        return DEFAULT_TIMEOUT
    return value if 0 < value < float("inf") else DEFAULT_TIMEOUT


def run(cmd, cwd, env=None):
    try:
        out = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout(),
                             stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def git(cwd, *args, env=None):
    """Takes no optional lock: run() kills a slow `git status`, which would leave its index.lock behind."""
    return run(["git", "--no-optional-locks", "-C", cwd, *args], cwd, env)


def kit_env():
    return {name: value for name, value in os.environ.items() if name not in REPO_VARS}


def kit_git(*args):
    return git(KIT, *args, env=kit_env())


def pin_gh_repo(top):
    """Points gh at origin's github.com repo. Without one it drops an inherited GH_REPO, which would name another
    repo, and leaves the choice to gh."""
    url = (git(top, "config", "--get", "remote.origin.url") or "").strip()
    m = re.search(r"^(?:[\w.+-]+://(?:[^@/?#]+@)?|(?:[^@/:]+@)?)github\.com(?::\d+)?[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url, re.I)
    if m:
        os.environ["GH_REPO"] = m.group(1)
    else:
        os.environ.pop("GH_REPO", None)


def baseline(cwd):
    paths = git(cwd, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir")
    if not paths or len(paths.splitlines()) != 3:
        return []
    top, git_dir, common_dir = paths.splitlines()
    primary = os.path.dirname(common_dir)
    branch = (git(top, "branch", "--show-current") or "").strip()
    if not branch:
        branch = "detached at " + (git(top, "rev-parse", "--short", "HEAD") or "?").strip()
    if os.path.realpath(git_dir) == os.path.realpath(common_dir):
        where = "primary checkout"
    else:
        where = f"worktree {top} (primary: {primary})"
    head = f"{os.path.basename(primary)} · {branch} · {where}"
    status = git(top, "status", "--porcelain")
    match = ISSUE.match(branch)
    issue = match.group(1) if match else None
    pin_gh_repo(top)
    with ThreadPoolExecutor(7) as pool:
        kit = pool.submit(kit_behind)
        parts = [pool.submit(worktrees, top), pool.submit(pull_request, top, branch),
                 pool.submit(issue_labels, top, issue), pool.submit(databases, top, primary, issue),
                 pool.submit(overdue_checks, top), pool.submit(monthly_runs, top, primary)]
        rest = [line for part in parts for line in part.result()] + setup_drift()
    lines = changes(status, MAX_LINES - 1 - len(rest) - len(kit.result())) + rest
    # The head and the kit line keep their paths whole; titles, labels and file names are cut.
    return [head] + [line if len(line) <= MAX_CHARS else line[:MAX_CHARS - 1] + "…" for line in lines] + kit.result()


def changes(status, room):
    """The uncommitted summary and up to MAX_FILES of its files, in at most `room` lines when it has to shrink."""
    if status is None:
        return []
    entries = status.splitlines()
    if not entries:
        return ["uncommitted: none"]
    lines = [f"uncommitted: {len(entries)} file{'s' if len(entries) != 1 else ''}"]
    room -= 1
    if len(entries) <= min(MAX_FILES, room):
        return lines + ["  " + e for e in entries]
    shown = max(0, min(MAX_FILES, room - 1))
    lines += ["  " + e for e in entries[:shown]]
    if room > 0:
        lines.append(f"  … {len(entries) - shown} more")
    return lines


def worktrees(top):
    listing = git(top, "worktree", "list", "--porcelain")
    if listing is None:
        return []
    linked = sum(line.startswith("worktree ") for line in listing.splitlines()) - 1
    return [f"{linked} linked worktrees; dk-gc --dry-run lists this repo's finished ones"] if linked >= MIN_WORKTREES else []


def gh_json(top, *args):
    out = run(["gh", *args], top)
    if out is None:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def pull_request(top, branch):
    prs = gh_json(top, "pr", "list", "--head", branch, "--state", "open",
                  "--json", "number,title,url,isCrossRepository", "--limit", "100")
    if not isinstance(prs, list):
        return []
    prs = [pr for pr in prs if not pr.get("isCrossRepository")]  # --head also matches a fork's branch of that name
    if not prs:
        return ["PR: none open for this branch"]
    pr = prs[0]
    return [f"PR #{pr.get('number')} open: {pr.get('title')} {pr.get('url')}"]


def issue_labels(top, issue):
    if not issue:
        return []
    data = gh_json(top, "issue", "view", issue, "--json", "number,title,state,labels")
    if not isinstance(data, dict):
        return []
    labels = ", ".join(label.get("name", "") for label in data.get("labels") or []) or "none"
    return [f"issue #{issue} ({str(data.get('state', '')).lower()}) {data.get('title')}: labels {labels}"]


def databases(top, primary, issue):
    """The dk-pg containers for this issue: dk-pg labels them with the primary checkout's path."""
    if not issue:
        return []
    out = run(["docker", "ps", "--filter", f"label=dk.root={primary}", "--filter", f"label=dk.issue={issue}",
               "--format", "{{.Names}}\t{{.Ports}}"], top)
    if out is None:
        return []
    rows = [row.replace("\t", " ") for row in out.splitlines() if row.strip()]
    if not rows:
        return [f"dk-pg: none running for #{issue}"]
    lines = [f"dk-pg #{issue}: {row}" for row in rows[:MAX_DBS]]
    if len(rows) > MAX_DBS:
        lines.append(f"dk-pg #{issue}: … {len(rows) - MAX_DBS} more")
    return lines


def overdue(comments, now):
    """Whether one issue's last fixed-form due date has passed with no verdict posted at or after it."""
    due = None
    for comment in comments:
        found = DUE_LINE.findall(str(comment.get("body") or ""))
        if found:
            due = found[-1]
    if due is None:
        return False
    at = datetime.strptime(due, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
    if at > now:
        return False
    for comment in comments:
        posted = datetime.strptime(str(comment.get("createdAt")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if posted >= at and VERDICT.search(str(comment.get("body") or "")):
            return False
    return True


def overdue_checks(top):
    """The open awaiting-verification issues whose post-deploy check is overdue; nothing when none is or gh fails."""
    try:
        issues = gh_json(top, "issue", "list", "--state", "open", "--label", "awaiting-verification",
                         "--json", "number,comments", "--limit", "100")
        if not isinstance(issues, list):
            return []
        now = datetime.now(timezone.utc)
        late = []
        for issue in issues:
            try:
                if overdue(issue["comments"], now):
                    late.append(int(issue["number"]))
            except Exception:
                continue  # fail open: an issue gh answered in another shape, or a date that does not exist
        late.sort()
    except Exception:
        return []
    if not late:
        return []
    names = ", ".join(f"#{n}" for n in late[:MAX_OVERDUE]) + (", …" if len(late) > MAX_OVERDUE else "")
    return [f"post-deploy checks overdue: {len(late)} ({names}); dk:post-deploy-check runs them"]


def claude_config():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def monthly_runs(top, primary):
    """The monthly runs this repo has what they need for and that ran over MONTHLY_DAYS days ago or never; fails
    open."""
    try:
        wanted = []
        if os.path.isfile(os.path.join(top, "docs", "agents", "workflow.md")):
            # Claude Code files a session's transcript under its launch directory, every other character a dash; a
            # worktree's directory starts with its primary checkout's.
            prefix = re.sub(r"[^A-Za-z0-9]", "-", primary)
            try:
                sessions = os.listdir(os.path.join(claude_config(), "projects"))
            except FileNotFoundError:
                sessions = []
            if any(name.startswith(prefix) for name in sessions):
                wanted.append("retro")
        if os.path.isfile(os.path.join(top, "docs", "agents", "verify.md")):
            wanted.append("verify-doc-check")
        if not wanted:
            return []
        url = REPO_URL.search((git(top, "config", "--get", "remote.origin.url") or "").strip())
        repo = url.group(1) if url else primary
        path = os.environ.get("DK_RUNS_FILE") or os.path.join(claude_config(), "plugins", "data",
                                                               "dk-guard-dk-agent-kit", "runs.jsonl")
        last = {}
        try:
            with open(path) as f:
                lines = f.read().splitlines()
        except FileNotFoundError:
            lines = []
        except OSError:
            return ["monthly runs: cannot read the run record; dk-runs says why"]
        for line in lines:
            try:
                run = json.loads(line)
                at = datetime.strptime(run["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                if run["repo"] == repo and run["skill"] in wanted and at > last.get(run["skill"], at - DAY):
                    last[run["skill"]] = at
            except (ValueError, TypeError, KeyError):
                continue
        now = datetime.now(timezone.utc)
        due = []
        for skill in wanted:
            at = last.get(skill)
            if at is None:
                due.append(f"/dk:{skill} (none recorded)")
            elif now - at > MONTHLY_DAYS * DAY:
                due.append(f"/dk:{skill} (last {at:%Y-%m-%d}, {(now - at).days} days ago)")
    except Exception:
        return []
    return [f"monthly runs due: {', '.join(due)}; dk-runs lists the last runs"] if due else []


def merged(have, layer):
    """bootstrap.sh's jq merge: objects key by key, arrays gain what they lack, the layer's scalars win."""
    if isinstance(have, dict) and isinstance(layer, dict):
        return {**have, **{key: merged(have.get(key), value) for key, value in layer.items()}}
    if isinstance(have, list) and isinstance(layer, list):
        return have + [entry for entry in layer if entry not in have]
    return have if layer is None else layer


def behind(have, target, layer, path=""):
    """The keys and array entries of layer that have must change to match target, each as one item."""
    if layer is None or have == target:
        return []
    if all(isinstance(node, dict) for node in (have, target, layer)):
        return [item for key, value in layer.items()
                for item in behind(have.get(key), target.get(key), value, f"{path}.{key}" if path else key)]
    if all(isinstance(node, list) for node in (have, target, layer)):
        return [f"{path} {entry}" for entry in layer if entry not in have]
    return [path]


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def setup_drift():
    """What `bootstrap.sh --apply` would still write for the kit: the zsh alias list and the settings fragment, at
    the paths and by the merge bootstrap.sh uses. Nothing outside a kit checkout; fails open, on a settings file
    that is not JSON too, which stops bootstrap.sh as well."""
    try:
        fragment_file = os.path.join(KIT, "settings", "user.fragment.json")
        if not os.path.isfile(fragment_file):
            return []
        config = os.path.join(os.path.expanduser("~"), ".config", "dk-agent-kit")
        settings_file = os.environ.get("CLAUDE_SETTINGS") or os.path.join(os.path.expanduser("~"), ".claude",
                                                                          "settings.json")
        private_file = os.environ.get("DK_PRIVATE_SETTINGS") or os.path.join(config, "private.json")
        settings = read_json(settings_file) if os.path.isfile(settings_file) else {}
        fragment = read_json(fragment_file)
        target = merged(settings, fragment)
        if os.path.isfile(private_file):  # merged last, so its scalars win over the fragment's
            target = merged(target, read_json(private_file))
        shell = os.environ.get("SHELL") or pwd.getpwuid(os.getuid()).pw_shell
        missing = []
        # bootstrap.sh writes no alias list without a zsh on PATH.
        if (os.path.basename(shell) == "zsh" and shutil.which("zsh")
                and not os.path.exists(os.path.join(config, "zsh-aliases"))):
            missing.append("zsh alias list")
        missing += behind(settings, target, fragment)
    except Exception:
        return []
    if not missing:
        return []
    lead = "dk-agent-kit setup behind, run its ./bootstrap.sh: "
    more = f" and {len(missing) - MAX_MISSING} more" if len(missing) > MAX_MISSING else ""
    shown = missing[:MAX_MISSING]
    room = (MAX_CHARS - len(lead) - len(more)) // len(shown) - len(", ")  # so baseline() never cuts the count
    return [lead + ", ".join(item if len(item) <= room else item[:room - 1] + "…" for item in shown) + more]


def start_fetch_when_old(record):
    """Starts `git fetch` in the kit checkout and leaves it running, unless FETCH_HEAD, the record, is young. Git
    writes the record before it reaches the remote, so a fetch that fails or hangs is not started again for an hour
    either. The fetch has no terminal and no password dialog to ask in."""
    try:
        if time.time() - os.stat(record).st_mtime <= FETCH_AGE:
            return
    except FileNotFoundError:
        pass  # never fetched since the clone
    except OSError:
        return
    try:
        subprocess.Popen(["git", "-C", KIT, "fetch", "--quiet", "origin"], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env={**kit_env(), "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "",
                              "SSH_ASKPASS_REQUIRE": "never"})
    except OSError:
        pass


def kit_behind():
    """How many commits of origin/main, as last fetched, the kit checkout's HEAD lacks, and the command that gets
    them; starts a fetch for the next session when the last one is over FETCH_AGE seconds old."""
    if not os.path.exists(os.path.join(KIT, ".git")):
        return []
    with ThreadPoolExecutor(3) as pool:
        origin = pool.submit(kit_git, "remote", "get-url", "origin")
        behind_by = pool.submit(kit_git, "rev-list", "--count", "HEAD..refs/remotes/origin/main")
        record = pool.submit(kit_git, "rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD")
    if not origin.result():
        return []
    if record.result():
        start_fetch_when_old(record.result().rstrip("\n"))
    count = (behind_by.result() or "").strip()
    if count in ("", "0"):
        return []
    return [f"dk-agent-kit checkout is {count} commit{'s' if count != '1' else ''} behind origin/main: "
            f"git -C {shlex.quote(KIT)} pull --ff-only, then /reload-plugins"]


def main():
    try:
        data = json.load(sys.stdin)
        lines = baseline(data.get("cwd") or os.getcwd())
    except Exception:
        return  # fail open: say nothing rather than something wrong
    if lines:
        print("\n".join(lines[:MAX_LINES]))


if __name__ == "__main__":
    main()
