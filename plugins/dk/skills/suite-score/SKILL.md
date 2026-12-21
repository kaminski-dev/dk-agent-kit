---
name: suite-score
description: "Score a test suite: undo past fixes one at a time and count how many its tests catch."
disable-model-invocation: true
---

# Suite score

A suite is worth the bugs it would catch if they came back. The score undoes past fixes one at a time and counts the ones a test notices. Run it before a suite is replaced or pruned, on the replacement too, with the same fixes; and when asked how good a repo's tests are.

`<base directory>` below is the one this skill's header names, written out literally like every other placeholder. `python3 -I <base directory>/suite-score --help` gives the outcomes, the options, the runners it reads, and what it never touches.

## 1. List the fixes

`python3 -I <base directory>/suite-score propose <range>` prints the commits that touch tests and code and name an issue; save its output in the session's scratch directory. Then read each subject, and the diff where the subject leaves it open, and delete every line that fixed no bug (a feature, a refactor, tests removed). Many of the rest will no longer come off (`no mutant`), older ones most, so take a range with about twice the fixes you want scored. Done when every line left is a fix.

## 2. Choose the commands

- `--test`: the command the repo's verify doc names for the suite (**Suites**), narrowed to the area being scored. Leave out tests that read the source text, such as a banned-pattern check: they go red at the old code's look, not at the bug.
- **Database**: when its database is missing, a test must fail. One that skips instead passes with every fix undone, and the score reads as a worthless suite. Set the variable that makes it fail, and start the database first.
- `--setup`: the fresh-worktree install from `docs/agents/workflow.md`. Every worktree starts bare.

## 3. Run

```sh
python3 -I <base directory>/suite-score corpus <fixes file> --test '<command>' --setup '<install>' --ref <ref> --out <scratch directory>
```

It runs the tests once with nothing undone, then once per fix, twice when tests elsewhere caught it. Time the first run, and start the command in the background with a `timeout` that covers the list; split a list that needs more than two hours into files with an `--out` each.

## 4. Report

Read `results.json` before the counts go out:

- `caught`: the failing tests' names fit the bug. A name that has nothing to do with it is a finding about that test.
- `no result`: its log says what broke. Fix the command and run those fixes again.

Report the ref, the test command, and the counts **of the fixes that ran** (`caught`, `caught only by its own tests` and `not caught`), with `does not build`, `no mutant` and `no result` beside them as not scored. `caught only by its own tests` means only files the fix touched noticed, as a rule the test it brought, so give it its own number. A replacement suite no longer holds those files: compare the two suites on the sum of both caught counts. What to do with the score is the maintainer's.
