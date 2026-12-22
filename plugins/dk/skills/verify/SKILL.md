---
name: verify
description: "Prove a change works by driving it in a stack you started, against a control run of the pre-fix state. Use before calling any change verified, or when asked to verify or prove a fix."
---

# Verify

**Verified** means driven in a stack you started, with the proof matched to what changed and a **control run** that shows the pre-fix behaviour. Passing gates are the floor, never the proof.

This skill is the protocol. The repo's facts live in its `docs/agents/verify.md` ([repo-doc.md](repo-doc.md) lists what one holds, for whoever writes it); read it before step 1. When a repo has none, take the start command from its README or `AGENTS.md` and name each fact you had to discover in the PR, so the doc can be written from it.

Each run starts in a fresh **run directory**: `mkdir -p "$SCRATCH/<N>" && mktemp -d "$SCRATCH/<N>/verify.XXXXXX"`. Shell variables last one Bash call, so write the path it prints literally in every later command; `$RUN` below stands for it. Everything the run writes goes in `$RUN`.

## 1. Owe the proof

List what the diff changes and take the matching rows; each row touched is owed in full.

| Change | Proof |
| --- | --- |
| Handler or endpoint | unit tests, the repo's integration suite, and one request against the running API, through the UI or with the login from step 3 |
| Migration | the stack started on a fresh database, then the migration run down and up again with the repo's migration tool, so the Down half runs; and the migration run on a database that holds rows written before it (**History data** in the repo's verify doc): a column that classifies existing rows is filled for them, or the PR says why old rows need no value |
| Read rule over stored rows (which rows a list, a count, a notification or a report shows) | the old rule (the control, step 4) and the new one both run on production-shaped rows (**History data** in the repo's verify doc), and the PR lists the rows that differ in either direction, or says none do |
| UI | a browser at desktop and phone width (step 5), the flow the issue describes driven beyond the page load, console clean |
| External service (mail, storage, push, payments) | unit tests at the service boundary, plus the handler's behaviour observed with the service absent or stubbed as the repo doc says |
| Bug fix | a regression test seen **red** on the pre-fix state, or by mutating the fix, before its green run counts. **The red run**: `python3 -I <base directory>/../suite-score/suite-score branch <base> --test '<command>' --setup '<install>'` undoes the change in a throwaway worktree, keeps its tests and runs the command. The test is seen red once the `caught` list names it; `not caught` (exit 1) means no test notices the fix, and after `does not build` you mutate the fix by hand. It then undoes each part of a caught fix on its own: each part it prints as `not caught: <file>:<lines>` (exit 1) owes a test that turns the part `caught`, or a line in the evidence that says why the part needs none. The per-part lines, the last run's, go into `$RUN/evidence.md`. `<base>` is the control's (step 4), `<command>` the suite's from the verify doc, `<install>` the fresh-worktree setup from `workflow.md`. **Where the case goes**: it joins the suite the repo's verify doc names for the area (**Suites**), as a row of its table or a story in its harness. A new test file is right when no suite covers the area, and the PR says so in one line. **No correct seam**: when every place a test can sit is shallower than the bug (a single-caller test for a bug that needs several callers, a unit test that cannot replay the chain that triggers it), the control run (step 4) on the original scenario, red then green, stands in the test's place once the report and the PR name the missing seam and why the available one falls short; with no such record, the regression test is owed |
| Performance claim (a speedup, a regression, a throughput or latency) | the limiter named from a profile or system counters taken in a run you do not report (why is it not twice as fast?), and the decision rule written before the first run: the result that changes the decision, the noise floor, and an error threshold (normally zero wrong outputs) past which the change rejects the claim whatever its speed. Both sides run tuned as production runs them, with errors counted (failed requests, wrong outputs); at least 5 runs per side, alternating the control (step 4) and the change, reported as median and range, with each side's error count beside the threshold; the work confirmed to have happened inside the timed region (requests served, rows written, results used). Spread is the wider of the two sides' ranges (max minus min) and effect the absolute difference of the medians, both in the metric's own unit: a spread larger than the effect makes the verdict **inconclusive**, whatever the medians say |
| Refactor (the change claims no behaviour difference: a move, a rename, a dependency swapped behind an unchanged interface) | a differential run: one list of scenarios that covers every entry point the diff touches, each driven on the control (step 4) and on the change with the same input, and the outputs compared; no difference is the proof. A difference is a finding: fixed, or named in the PR as intended, and an intended difference owes the row for its own kind of change. One mutation of the refactored code, run through the same scenarios, must change an output or turn a test red before the comparison counts; a mutation nothing notices means the scenarios miss the code: rework them and run again |

A change no row covers (docs, CI, tooling) owes what the Evidence section of the repo's `workflow.md` asks. Done when every changed area has its proof named.

**Tier.** Run `python3 -I <base directory>/../code-review/tier <base>`, with `<base directory>` the one this skill's header names and `<base>` the branch's base, both written out literally; its line starts with the tier. In the `small` tier the proof is a regression test seen red, then green, placed as the Bug fix row says, or for a visible change one screenshot at 390 × 844 (step 5) that shows it, served by the frontend alone: no rest of the stack (steps 2 and 3) and no control run (step 4) outside the Bug fix row's no-seam case, and the red run is the before. In the `small` tier a refactor owes the existing tests that cover the touched code, unedited and green on the change, and one caught mutation: no stack and no control run. The `standard` and `risky` tiers owe the rows above in full. When the line ends with `old rows: <path>`, the change owes the Migration row or the Read rule over stored rows row, or both.

## 2. Start the stack

- **Database**: the repo doc says whether the stack needs one. For Postgres, `dk-pg up <N>` starts a throwaway Postgres and prints its URL; its header lists the other commands and options. Point the stack and the integration suite at that URL.
- **Ports**: before starting a process, `lsof -iTCP:<port> -sTCP:LISTEN` shows the port free; a stale process from an earlier run answers with old code. Use the repo doc's way of moving to a free port.
- **External services**: stub them or leave them absent, as the repo doc says per service. The stack never talks to a production service.
- **Files**: logs, cookie jars, stub output and builds go in `$RUN`.
- **Long runs**: a stack's first start, a drive of both sides, a stress or performance series and a mutation run name their `timeout` (`dk:issue-flow` step 4).

Note every process and port you start; step 7 removes them.

## 3. Log in

The repo doc says whether the API needs a login; an API without one is called without credentials, and this step ends there. The usual shape: a login request sets an HttpOnly session cookie; reads accept the cookie, and writes (POST, PUT, PATCH, DELETE) also need `Authorization: Bearer <access token>`, or they answer 401 (CSRF protection). The seeded user, the password and where the token comes from (a token endpoint, or the cookie's value) are in the repo doc. When a later write gets 401, the token expired: fetch it again.

## 4. Control run, then the change

Drive one scenario twice, with the same input and the same steps:

1. **Control**: the pre-fix state, built in a throwaway worktree (`git worktree add --detach "$RUN/base" <base>`), with `<base>` the branch's base from `workflow.md` by default, or the branch's last pre-fix commit when the bug came in on this branch: the parent (`<fix sha>^`) of the fix's first commit, which still has the bug. It shows the bug, or the feature's absence.
2. **Change**: your branch, which shows the fix.

For a fix, a control that already behaves correctly means the scenario misses the bug: rework the scenario until the control fails, then run the change. Keep the output of both runs; they are the before and after of the PR's evidence.

## 5. Browser

A change that owes a screenshot or the UI row reads [browser.md](browser.md) before it opens a browser: which browser to drive, the two widths, console errors, and where the screenshots go.

## 6. Evidence

Each proof owed in step 1 appears in the PR's Evidence section (`dk:pr`) as a before and after: control and change output, test runs, screenshots. Write it first to `$RUN/evidence.md`, with the rows owed and the commit each side ran on: `dk:code-review` hands that file to its Proof axis. A proof that runs only in CI waits for it as `dk:issue-flow` step 6 says.

## 7. Tear down

Before reporting, stop what you started: every process (its port is free again under `lsof`), your browser (`browser_close`, or the script's `browser.close()`), `dk-pg down <N>` when you started one, and `git worktree remove "$RUN/base"`. The files stay in `$RUN` with the session's scratch. Done when none of your ports listens, `git worktree list` no longer shows `$RUN/base` and, with dk-pg, `dk-pg status <N>` prints `none running`.
