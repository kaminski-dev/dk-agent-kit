---
name: implement-spec
description: "Implement a whole epic (a spec issue and its sub-issues) on one integration branch."
argument-hint: "Spec issue number"
disable-model-invocation: true
---

You have been provided a spec: a GitHub issue labelled `spec`, whose sub-issues are the tickets that implement it. Read `docs/agents/issue-tracker.md` for the tracker commands; if it is missing, tell the user to run `/dk:setup`. Call the Skill tool with `dk:issue-flow` for the branch, scratch, commit and PR rules every agent here follows.

The goal is the entire spec implemented on a single **integration branch**, merged into the base (`dk:issue-flow` step 2) through one PR that closes the spec and every ticket.

The tickets are not a list of steps. They are a **task graph** with blocking relationships between them. This means there is always a **frontier** of tickets which are ready to be grabbed.

Communication to and from subagents should be sparse. Communicate primarily through **context pointers**: to the spec, tickets, research notes, and previous commits. Don't duplicate information already available via pointers.

**Implementer subagents** should be run in the background where possible for maximum concurrency.

## Steps

1. Read the spec and tickets (`gh issue view <spec> --json title,body,comments` and its sub-issues) to understand the task graph, then run the **preflight** from the repo's checkout, with `<base directory>` the one this skill's header names, written out literally: `python3 -I <base directory>/preflight.py <spec>`. It prints the tickets that can finish now (the first **frontier**), those waiting on a ticket inside the spec, and those that cannot finish, each with its reason: a blocker outside the spec, or no `ready-for-agent` label. When it exits 3, stop here with no worktree created, and tell the user each ticket under **Cannot finish** with its reason.

2. (optional) Use an **exploration subagent** to conduct any exploration required by the tickets - relevant codebase files or external documentation. It saves its Markdown notes in `$SCRATCH/<spec>/notes/`, outside the repo and readable by every later subagent, so **implementer subagents** focus on implementation rather than exploration. When `docs/research/` already holds a `dk:research-codebase` document for this spec, point at it instead.

3. Create the integration branch and its worktree from the remote base: `git worktree add ~/workspace/<prefix>-<spec> -b feat/<spec>-<slug> origin/<base>` (prefix from `docs/agents/workflow.md`).

4. Use a fresh **implementer subagent** for each ticket, each in its own worktree on its own branch made from the integration branch: `git worktree add ~/workspace/<prefix>-<ticket> -b <type>/<ticket>-<slug> feat/<spec>-<slug>`. Create the worktrees and launch the implementers by the fan-out rules in `dk:issue-flow` step 2. Each implementer subagent:
   - works only inside its worktree and its own `$SCRATCH/<ticket>/`;
   - calls the Skill tool with `dk:tdd` to build the ticket, committing after each green step;
   - follows the scope-intake rule from `dk:issue-flow` for anything new it finds;
   - merges the integration branch tip into its own branch and reruns the gates before reporting done.

5. Once an **implementer subagent** completes, merge its work to the integration branch with a **merger subagent**, then remove the ticket's worktree.

6. If this changes the **frontier** of available tickets, kick off more **implementer subagents** to work on the new tickets. This allows for maximum concurrency.

7. Once all tickets are complete, call the Skill tool with `dk:verify` and prove the whole spec in a running stack. Then launch a single fresh **implementer subagent** for the review, briefed as the author of the integration diff, in its own worktree off the integration branch, made by you as in step 4 (`git worktree add ~/workspace/<prefix>-<spec>-review -b fix/<spec>-review feat/<spec>-<slug>`). There it calls the Skill tool with `dk:code-review` against `origin/<base>` with `#<spec>` as its spec and, as its evidence, the `$RUN/evidence.md` your `dk:verify` run wrote (its path in the brief, written out), so every step of the review runs in its worktree, answers the findings by `dk:code-review`'s **Answer findings** step (ledger, round budget, shortstat), as `dk:implement` does, and reports the tier line, the rounds, the ledger and the reviewers' `PR must carry:` lines. A **merger subagent** merges its branch into the integration branch before step 8, as in step 5: the integration branch changes only through merger subagents.

8. Open one PR from the integration branch into the base, body from the `dk:pr` skill carrying step 7's ledger and `PR must carry:` lines, with a `Closes #N` (or `Refs #N`, per `dk:issue-flow`) line for the spec and for every ticket, then watch it and hand it over through `dk:issue-flow` step 6's **Ready gate.**

9. Clean up all remaining **implementer subagent** worktrees.
