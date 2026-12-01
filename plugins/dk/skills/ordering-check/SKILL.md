---
name: ordering-check
description: "Check whether events in a bad order can break a promise the code makes, and leave a failing replay test for each order that does. Use for retries, concurrent writers, webhooks, stale claims or status lifecycles."
---

<!-- Adapted from cursor/plugins pstack@ae5650f skills/create-formal-verification-skill, skills/statechart, MIT (© 2026 Lauren Tan). Changed for dk-agent-kit: the check runs once and leaves a replay test instead of a project-local verify skill; a bounded explorer on the real code is the default tool; a TLA+ model, checked through a pinned statechart, only for actors or a clock one test process cannot drive; the replay rule and the view's labelling rules applied to the report. -->

# Ordering check

A test pins the one order of events someone thought of. This skill checks a **promise** the code makes ("one decision email per idempotency key", "a Checkout settles exactly once") against every order of the events that reach it, within a stated **bound**, and answers in one of two ways: a failing **replay** test for each order that breaks the promise, or a pass with its bound.

The skill writes tests and scratch files only, and never commits or pushes. Product code changes only when the user asks.

**Where the run lives.** Inside an issue (started from one, or in its worktree), `<N>` is that issue and the run works in its worktree, made by `dk:issue-flow` step 2 when none exists. Outside one, the run works in a throwaway worktree, `git fetch -q origin`, then `git worktree add --detach "$SCRATCH/<slug>/wt" origin/<base>` (`$SCRATCH` the session's scratchpad directory, `<slug>` a short name for the area, `<base>` the branch worktrees start from in `docs/agents/workflow.md`), and `<N>` below reads as `<slug>`. Scratch files go in `$SCRATCH/<N>/ordering-check/`.

## 1. Pick the promise

Start where the user or the issue points. Given only an area, read its code, tests, docs and `GLOSSARY.md`, and pick the promise where a break harms users most and the tests reach the breaking order least: the strongest target in the area, not the easiest to check. Answer from the code; ask the user (AskUserQuestion) only when two readings of the promise remain that the code and docs do not settle.

Then list the **events** that can reach the promise: requests, retries, webhooks, jobs, sweeps, a second actor doing the same thing, time passing. Each event is true to the code: one step in the check is one indivisible step in the code (a statement, a transaction), so a read and a later write in separate transactions are two events, and a reviewer can open each at its `file:line` (an event outside the repo, such as a payment on the provider's page, names the fake that plays it). Two code steps may run as one event to keep the bound in reach; the report's **Bound** names each such merge.

A "time passes" event ages every timestamp the code compares (claims, outbound messages, leases, retry windows), not only the one in the rule, in the explorer or the model and in every replay: grep the code under check for comparisons against now, in the database's clock (`now()` in SQL) as well as the process's, and age each of them. When the code's clocks run at different scales (a lease of minutes beside a watch of days), write one "time passes" event per scale, never while an operation shorter than that scale is in flight: a day does not pass inside a 15-second call.

Done when the rule and the harm are one sentence each in the glossary's words, and every event names its `file:line`.

## 2. Pick the tool

The **bounded explorer** fits when the state lives in the repo's own store and every actor can be driven from one test process with the repo's own fakes. A **TLA+ model** fits when an actor or the clock cannot be driven that way: browser tabs and a cookie jar, a third-party API's uncertain answer, leases timed by a clock outside the process. A **TLA+ model** also fits when the shortest suspected break needs more steps than the explorer reaches under its `timeout 120`, where many actors, boundary answers and clocks meet. Write the choice and its reason in one sentence.

When the rule picks a TLA+ model, step 3 is [tla.md](tla.md): the model's actions are step 1's events, and from step 4 on the model stands where the explorer does.

## 3. Run the explorer

The explorer is a test file in the repo's own test style, placed where its test runner loads the repo's fixtures and fakes. It calls the real functions, with fakes only at the boundaries the suite already fakes (a mailer, a payment API, a clock). To run other events between the steps of one function, pause it in a wrapper around its store or fake that blocks until the explorer lets it go on. It runs every sequence of events up to N steps, each from fresh state, and asserts the rule after each step; it goes through lengths in ascending order, so the first failing sequence it keeps per broken rule is the shortest. Start N at the length the shortest suspected break needs, at least 4, and raise it by one, each run under `timeout 120`: a run the timeout ends sets the bound at the last N that finished. Where `timeout` is missing (stock macOS), `perl -e 'alarm 120; exec @ARGV or die "exec $ARGV[0]: $!\n"' <command>` bounds the run the same way, its exit 142 standing for `timeout`'s 124.

Done when the explorer prints how many sequences it ran, the longest length, and each broken rule's shortest failing sequence or none.

## 4. Replay each path

No path is reported as a bug until a replay test on the real code reproduces it, with one test step per explorer step or model action. Write each shortest failing sequence out as a plain test: the steps spelled out in order, no generator, no loop over sequences, named for the rule, in the repo's test style and fixtures. Run it on the current code: it goes **red** on the rule's assertion, and a skipped test is not a run.

A path that does not reproduce is a mistake in the explorer or the model until shown otherwise, and the report says what was wrong: a step that is two steps in the code, a fake or a model choice that answers unlike the boundary, a timestamp left unaged, a clock step real durations forbid. Fix it, run it again, and replay what it finds then. The rule and its events stay as step 1 wrote them, whatever the run finds: a finding stays a finding, also when an existing test or a closed issue pins the breaking order on purpose, which the report then names.

Done when every broken rule has a replay test that is red on the current code.

## 5. See it fail on a pass

A pass is reported only after the explorer caught a planted break in a throwaway worktree. When no sequence breaks the rule, add a detached worktree under `$SCRATCH/<N>/ordering-check/`, plant one break in the guarded code there (remove a check, reorder two steps), copy the explorer in and run it. It must go red; the report names the break. When it stays green, the explorer is what is wrong: fix it and plant the same break again. On a model, the same break also goes into a copy of the model, in the action that stands for the guarded code, and TLC must report the rule broken; that path, replayed in the worktree, goes red. Remove that worktree afterwards.

## 6. Leave the replay tests

The explorer is deleted when the run ends, and what stays is one plain replay test per broken path. Its source goes into `$SCRATCH/<N>/ordering-check/` first, so the run can be repeated. A model, its view, its chart and TLC's output live in `$SCRATCH/<N>/ordering-check/model/`, never in the tree.

- **Inside an issue**: the replay tests stay in the test tree, uncommitted: the red step `dk:tdd` starts from when the bug is worked on.
- **Outside an issue**: for each broken path, search issues for the same rule, closed ones included, and comment on an open one that fits, or else file a new one, labelled `bug` and `needs-triage` and naming a closed one that fits, through `docs/agents/issue-tracker.md` and after `dk:issue-flow` step 1's **Ownership.** check. Either holds the path, the replay test's source and its output. Then remove the throwaway worktree, with `git worktree remove --force` since the replay test is untracked in it.

On a pass, no file stays in the tree.

## 7. Report

In this order:

1. **Rule**: one sentence, in the glossary's words.
2. **Harm**: one sentence: who is hurt, and how, when the rule breaks.
3. **Tool**: the bounded explorer or a TLA+ model, and why.
4. **Bound**: sequences run and the longest length, or for a model TLC's state count and the cap on each constant; the actors, and what was abstracted (each fake, each event left out).
5. **Paths**: each broken path as numbered steps in the code's words (its functions, statuses, rows), one step per line. For a model, as pstack's report gives them: the shortest path per broken rule, then the rules that hold and the rules not checked.
6. **Replay**: each replay test's path, or the issue it was filed in, and its red output; on a pass, the planted break and the red run on it. When a path did not reproduce, what the explorer or the model got wrong.
7. **Left out**: what the check does not cover, which stays with the ordinary tests.

A chart goes in only when it keeps to `dk:pr`'s diagram rules, otherwise the report gives the paths alone; a model's chart takes its labels from the view in [tla.md](tla.md). A run started from an issue posts the report on that issue as `dk:issue-flow`'s **Comments.** says, after its step 1 **Ownership.** check, with the explorer's source, or the model, its view and TLC's report, in a collapsed `<details>` block; when the issue's branch has or gets a PR, the same report is the PR's Evidence. A run outside an issue ends its report with the same `<details>` block.
