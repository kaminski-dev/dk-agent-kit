---
name: triage
description: Move issues and external PRs through a state machine of triage roles, categorise, verify, grill if needed, and write agent-ready briefs.
disable-model-invocation: true
---

# Triage

Move issues on the project issue tracker through a small state machine of triage roles. Tracker commands are in `docs/agents/issue-tracker.md`; the `dk:issue-flow` skill holds the shared workflow (scope intake, labels on merge, closing).

If this repo treats external pull requests as a request surface (see the issue-tracker config), triage covers them too: **a PR is an issue with attached code**, using the same roles, same states, and same machine, with a few deltas marked "for a PR" below. Resolve a bare `#42` to an issue or PR per the tracker config.

Every comment or issue posted to the issue tracker during triage follows `dk:issue-flow`'s rule for agent comments, in its step 6 **Comments.**: an issue's body opens as a comment does.

## Reference docs

- [AGENT-BRIEF.md](AGENT-BRIEF.md): how to write durable agent briefs
- [OUT-OF-SCOPE.md](OUT-OF-SCOPE.md): how the `.out-of-scope/` knowledge base works

## Roles

Two **category** roles:

- `bug`: something is broken
- `enhancement`: new feature or improvement

Five **state** roles:

- `needs-triage`: maintainer needs to evaluate
- `needs-info`: waiting on reporter for more information
- `ready-for-agent`: fully specified, ready for an AFK agent
- `ready-for-human`: needs human implementation
- `wontfix`: will not be actioned

For a PR, the same states read against the attached code: `ready-for-agent` means a brief is attached and an agent should take the next step on the diff; `ready-for-human` means it's ready for a human to merge.

Every triaged issue should carry exactly one category role and one state role. If state roles conflict, flag it and ask the maintainer before doing anything else.

These are canonical role names. The actual label strings, plus this repo's extra labels (`awaiting-verification`, `spec`), are in `docs/agents/triage-labels.md`. If it is missing, tell the user to run `/dk:setup`. An issue labelled `spec` is an epic: its sub-issues carry the state roles, and it never enters the task buckets below.

State transitions: an unlabeled issue normally goes to `needs-triage` first; from there it moves to `needs-info`, `ready-for-agent`, `ready-for-human`, or `wontfix`. `needs-info` returns to `needs-triage` once the reporter replies. The maintainer can override at any time; flag transitions that look unusual and ask before proceeding.

## Invocation

The maintainer invokes `/dk:triage` and describes what they want in natural language. Interpret the request and act. Examples:

- "Show me anything that needs my attention"
- "Let's look at #42" (issue or PR)
- "Move #42 to ready-for-agent"
- "What's ready for agents to pick up?"
- "Is #42 blocked?"

## Show what needs attention

Query the issue tracker and present three buckets, oldest first:

1. **Unlabeled**: never triaged.
2. **`needs-triage`**: evaluation in progress.
3. **`needs-info` with reporter activity since the last triage notes**: needs re-evaluation.

When PRs are in scope, include external PRs in these buckets and tag each line `[PR]` or `[issue]`. Discovery surfaces only *external* PRs (the tracker config defines who counts as external), so a collaborator's in-flight PR is not triage work. This filter is discovery-only; an explicitly named PR is always triaged regardless of author.

Show counts and a one-line summary per item. Let the maintainer pick.

## Show what's ready

The ready list is a read: open `ready-for-agent` issues with no open blocker, whether a native dependency or a `Blocked by: #n` line in the body (`owner/repo#n` for another repo's issue). From the repo's checkout, with `<base directory>` the one this skill's header names, written out literally, `<base>` the base from `dk:issue-flow` step 2 and `$SCRATCH` the session's scratchpad directory:

```sh
python3 -I <base directory>/ready.py --base <base> --worktree $SCRATCH/triage-code
```

It opens with `## Code`: `origin/<base>`, fetched, at its sha, and the detached worktree it put there, where triage reads code. Then `## Ready` and `## Blocked`, oldest first, each blocked issue with its open blockers; `--help` says how it decides. Present the Ready and Blocked sections as printed, one line per issue. "Is #42 blocked?" is the tracker doc's blocker read for that issue, plus any `Blocked by: #n` line in its body whose `#n` is open.

Done when every open `ready-for-agent` issue appears once: under Ready, or under Blocked with its open blockers.

## Triage a specific issue or PR

1. **Gather context.** Read the full issue or PR (body, comments, labels, author, dates; for a PR, the diff too). Parse any prior triage notes so you don't re-ask resolved questions. Explore the codebase in the detached worktree at `origin/<base>` that the ready listing hands out (run it first when this session has none), not the main checkout, whose branch can lag the base by days. Use the project's domain glossary, respecting ADRs in the area. Run two checks against the codebase: (a) **redundancy**: search for an existing implementation of the requested behavior by domain concept (not just the request's wording), and report where you looked. If found, it's an already-implemented `wontfix` (step 5). (b) **prior rejection**: read `.out-of-scope/*.md` and surface any that resembles this request. (c) **same surface**: search open issues on the same part of the product, as its user would name it (the editor's code block, not its language menu), or on the same files; when one is unstarted (no open or merged PR, no worktree), this issue is too, and both fit one PR, recommend one issue: this finding becomes a checklist item in the matched issue's body and an addition to its agent brief, and this issue closes as a duplicate naming it. Several issues in one triage: group them by surface first, one issue per group. (d) **premise**: for an issue filed in an earlier triage wave, check that it still holds on current `origin/<base>`.

2. **Recommend.** Tell the maintainer your category and state recommendation with reasoning, plus a brief codebase summary relevant to the request (including whether it's already implemented). Wait for direction. When triaging several issues, finish the legwork on all of them first and present every decision that only needs a yes in one numbered round, each with your recommendation worded so "yes" accepts it; ask open questions only where the answer genuinely branches.

3. **Verify the claim.** Before any grilling, check that the claim holds up. For a bug, run the reporter's steps or the failing check the issue names (a scanner, a test, a CI job). For an ordering bug (a retry, a second writer, a stale claim) the reporter's steps do not reproduce, call the Skill tool with `dk:ordering-check`, started from this issue; the verification then quotes its failing replay test and the commit it failed at. An issue worktree that existed before this run can lag the base (`git merge-base --is-ancestor origin/<base> HEAD` fails in it): then run the replay test in step 1's worktree too, and the bug is confirmed when it fails there. For a PR, confirm the diff does what it claims: check it out, run the relevant tests or commands. Report what happened: confirmed (with code path), failed, or insufficient detail (a strong `needs-info` signal). Done when your report quotes each command you ran with its exit status or key output line, ready for the brief or the triage notes; a bug whose steps or check could not run goes to `needs-info`, its triage notes saying why.

4. **Grill (if needed).** If the request needs fleshing out, call the Skill tool twice, for `dk:grilling` and `dk:domain-modeling`, and grill it into shape a round of questions at a time, sharpening domain terms and recording glossary and ADR changes by the rule in `docs/agents/domain.md` as decisions land.

5. **Apply the outcome:**
   - `ready-for-agent`: post an agent brief comment ([AGENT-BRIEF.md](AGENT-BRIEF.md)).
   - `ready-for-human`: same structure as an agent brief, but note why it can't be delegated (judgment calls, external access, design decisions, manual testing).
   - `needs-info`: post triage notes (template below).
   - For `wontfix`, close the issue, with the comment depending on *why*:
     - **Already implemented**: the change already exists in the codebase. Point to where it lives; do **not** write to `.out-of-scope/` (that KB is for *rejected* requests, not built ones).
     - **Rejected (bug)**: give a polite explanation, then close.
     - **Rejected (enhancement)**: write to `.out-of-scope/`, link to it from a comment, then close ([OUT-OF-SCOPE.md](OUT-OF-SCOPE.md)).
   - `needs-triage`: apply the role. Optional comment if there's partial progress.

## Parallel waves

When several issues will go to `ready-for-agent` together and may be implemented in parallel, call the Skill tool with `dk:blast-radius` for its shared-modules check before posting the briefs. Record what it finds as blocking edges between the issues (tracker doc) or as an ownership note in each brief, so two implementers never edit the same module at once.

## Guard issues

A **guard issue** asks `dk-guard` to ask, deny or allow a command shape. It goes to `ready-for-agent` only with a past command that hit the shape, quoted in the brief with the verdict the guard gives it today: a line of `tests/hooks/replay_history.py` run over past transcripts, or a command found in a transcript under `~/.claude/projects`. That command becomes the guard's first failing case. Without one, park it: add the shape, the issue number and the search you ran (its command, date and call count) to `.out-of-scope/unhit-guard-shapes.md`, then close the issue as `wontfix` with a comment linking that entry. When a past command later hits a recorded shape, reopen its issue, take the entry out and triage it again.

## Quick state override

If the maintainer says "move #42 to ready-for-agent", trust them and apply the role directly. Confirm what you're about to do (role changes, comment, close), then act. Skip grilling. If moving to `ready-for-agent` without a grilling session, ask whether they want to write an agent brief.

## Needs-info template

```markdown
## Triage Notes

**What we've established so far:**

- point 1
- point 2

**What we still need from you (@reporter):**

- question 1
- question 2
```

Capture everything resolved during grilling under "established so far" so the work isn't lost. Questions must be specific and actionable, not "please provide more info".

## Resuming a previous session

If prior triage notes exist on the issue or PR, read them, check whether the reporter has answered any outstanding questions, and present an updated picture before continuing. Don't re-ask resolved questions.
