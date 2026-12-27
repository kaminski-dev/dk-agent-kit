---
name: setup
description: "Set up or refresh a repo's adapter files for the dk skills (tracker, labels, glossary rule, standards, workflow parameters)."
disable-model-invocation: true
---

<!-- Replaces mattpocock/skills setup-matt-pocock-skills (MIT); templates adapted from its seeds. -->

# Set up a repo for dk

The dk skills keep the shared process; each repo keeps only its own facts in small adapter files. This skill writes or refreshes them. It is idempotent: on a repo that already has them, it shows the drift and fixes only that.

| File | Holds | Read by |
|---|---|---|
| `docs/agents/issue-tracker.md` | `gh` recipes, sub-issues, blocking, scope amendments | every skill that touches issues |
| `docs/agents/triage-labels.md` | label strings | triage, to-spec, to-tickets, issue-flow |
| `docs/agents/domain.md` | glossary and ADR locations, the glossary change rule | domain-modeling, grill-with-docs, triage |
| `docs/agents/workflow.md` | repo parameters only, the risk paths, the stored-row paths, the CI paths and the mock boundaries | issue-flow, code-review's `tier`, dk-guard, `dk-testlint` |
| `docs/agents/verify.md` | stack start, stubs, suites, seeding, history data, login, endpoints | verify |
| `GLOSSARY.md` | the domain glossary (Matt's skills look for this name) | all |
| `CODING_STANDARDS.md` | judgement calls for review | code-review |
| `.claude/settings.json` | `env.GH_REPO` | the harness |
| `.claude/gate.sh` | the repo's gate, with the two checks the **Gate** step asks for | `dk-gate`, dk-guard's push hook |

## 1. Explore

Read what exists before proposing anything: `git remote -v`, `AGENTS.md` / `CLAUDE.md`, `docs/agents/*`, `GLOSSARY.md` or `CONTEXT.md`, `docs/adr/`, `CODING_STANDARDS.md`, `.claude/settings.json`, `.claude/gate.sh` and its self-test, `.gitignore` (are `docs/agents/` and `docs/research/` tracked? `git check-ignore -v docs/agents/x.md docs/research/x.md`), and the labels (`gh label list --limit 1000 --json name`).

## 2. Draft, then confirm in one round

Draft every change, then show the user the list with one recommended answer per decision, worded so "yes" accepts it:

- **Tracker and labels**: fill [issue-tracker.md](issue-tracker.md) and [triage-labels.md](triage-labels.md) from the repo's existing label table and workflow; list labels to create.
- **Glossary**: rename `CONTEXT.md` to `GLOSSARY.md` with `git mv`, and update every reference (`git grep -n 'CONTEXT\.md'`, excluding vendored and generated code). Fill [domain.md](domain.md) with the repo's existing glossary change rule, quoted from its docs.
- **Coding standards**: move the judgement calls from `AGENTS.md` (a "Code defaults" section or similar) into `CODING_STANDARDS.md` per [coding-standards.md](coding-standards.md). Lines that only navigate (where a module lives, which file to read first) stay in `AGENTS.md`.
- **Workflow**: cut `docs/agents/workflow.md` down to the parameters in [workflow-parameters.md](workflow-parameters.md); the shared sequence lives in the `dk:issue-flow` skill. Keep every repo-specific fact, and drop only lines `dk:issue-flow` states equally. Add its `## Risk paths` section when the repo has none, with the repo's own risky paths added, and its `## Stored-row paths` section the same way, with the globs of the repo's own queries found by reading its code.
- **Verify**: cut the repo's verify recipe down to `docs/agents/verify.md` with the facts `dk:verify`'s `repo-doc.md` lists (`../verify/repo-doc.md` from this skill's base directory); the protocol lives in the skill.
- **Gate**: `.claude/gate.sh` owes two checks. Each one it lacks (both, in a repo with no gate) is a gap, listed with the diff that closes it:
  - It calls `dk-testlint` and fails when that does. `dk-testlint --help` gives the line that finds the command under the push hook.
  - It fails when a test's database cannot start, proven by a case in the gate's own self-test: with Docker unreachable and a database test in the diff, the gate exits non-zero. A repo whose tests use no database owes only the first check.
- **AGENTS.md**: the pointer block below, replacing whatever section pointed at the workflow before.
- **Ignore rules**: a `.gitignore` exception for `docs/research/` when it is ignored.
- **Monthly runs**: on a host whose scheduler outlives the session and runs on this machine, offer one weekly task in the repo's T3 project per monthly run: prompt `/dk:retro scheduled`, and `/dk:verify-doc-check scheduled` when the repo has `docs/agents/verify.md`, each with `schedule: {type: "fixed_time", timeOfDay: "07:00", weekdays: [1]}`. Each run starts with `dk-runs due`, so the weekly task runs the skill about once a month and again after a missed week. T3 Code's scheduled tasks qualify (`schedule_task`, loaded with ToolSearch); Claude Code's `CronCreate` (session-only) and cloud scheduled tasks (no access to this machine's transcripts or Docker) do not, and there the session baseline's line on runs more than 35 days old is the only reminder.

Completion criterion for the draft: every file in the table above is either unchanged with a reason, or has a concrete diff.

## 3. Write through a PR

Call the Skill tool with `dk:issue-flow` and work in a worktree off `origin/pre-main` on `chore/dk-setup` (no issue number needed). Create missing labels with `gh label create`, and the monthly tasks the user accepted (they live in the host, not the PR). Commit, open the PR with the `dk:pr` body, and report it with the tasks' ids. The maintainer merges.

## AGENTS.md block

```markdown
## Workflow

Issues live in GitHub Issues and move issue → worktree → PR into `pre-main` → batch merge to `main`, which deploys. The dk skills carry the shared sequence (`dk:issue-flow`); this repo's parameters are in `docs/agents/workflow.md`, tracker commands in `docs/agents/issue-tracker.md`, labels in `docs/agents/triage-labels.md`, the glossary rule in `docs/agents/domain.md`, review standards in `CODING_STANDARDS.md`.
```
