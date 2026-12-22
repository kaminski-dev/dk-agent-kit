# Upstream sources

Each vendored or ported file, the commit it was taken from, and whether it was changed. The `Changes` cell is one word, `as-is` for a file identical to its upstream at the section's commit and `adapted` for any other, so a change to a vendored file edits its row only to turn `as-is` into `adapted` (`tests/test_skills.py` fails on any other cell). What the kit changed lives in the git history of its copy under `plugins/dk/`; the change notes written until 2026-12 are the prose rows at `1cf71a5` (`git show 1cf71a5:upstream/UPSTREAM.md`).

`upstream/sync.sh` reads this file and shows, per source, what changed upstream in the adapted paths since the recorded commit. Merging upstream changes is a manual edit through `dk:writing-for-agents`, recorded by bumping the commit here.

`sync.sh` parses two things, so keep them in this shape (`tests/test_skills.py` fails on either one broken):

- **Section heading**: `## <owner>/<repo> [label] (<license>) @ <short commit>[..<branch>]`. The first word is the GitHub repo; the commit ends the line, with `..<branch>` after it when `sync.sh` compares against that upstream branch instead of the default branch. One commit per section: a file taken at another commit of the same repo gets its own section.
- **Upstream path column** (the second): paths from the repo root, comma-separated, no globs and no shorthand (`pstack/skills/a, pstack/skills/b`, not `pstack/skills/a, b`). A directory covers everything under it. Backticks are ignored.

## mattpocock/skills (MIT) @ 4ae2317

| dk skill | Upstream path | Changes |
|---|---|---|
| code-review | skills/engineering/code-review | adapted |
| codebase-design | skills/engineering/codebase-design | adapted |
| diagnosing-bugs | skills/engineering/diagnosing-bugs | adapted |
| domain-modeling | skills/engineering/domain-modeling | adapted |
| grill-with-docs | skills/engineering/grill-with-docs | adapted |
| grilling | skills/productivity/grilling | as-is |
| handoff | skills/productivity/handoff | adapted |
| implement | skills/engineering/implement | adapted |
| implement-spec | skills/engineering/implement-spec | adapted |
| improve-codebase-architecture | skills/engineering/improve-codebase-architecture | adapted |
| pr | skills/engineering/pr | adapted |
| prototype | skills/engineering/prototype | adapted |
| research | skills/engineering/research | adapted |
| retro | skills/engineering/retro | adapted |
| tdd | skills/engineering/tdd | adapted |
| teach | skills/productivity/teach | adapted |
| to-spec | skills/engineering/to-spec | adapted |
| to-tickets | skills/engineering/to-tickets | adapted |
| triage | skills/engineering/triage | adapted |
| writing-for-agents | skills/productivity/writing-for-agents | adapted |
| setup | skills/engineering/setup-matt-pocock-skills | adapted |

## cursor/plugins pstack (MIT) @ ae5650f

| dk file | Upstream path | Changes |
|---|---|---|
| skills/blast-radius | pstack/skills/blast-radius | adapted |
| skills/ordering-check | pstack/skills/create-formal-verification-skill, pstack/skills/statechart | adapted |
| skills/ordering-check/tla-toolchain | pstack/skills/statechart/scripts/statechart | adapted |
| skills/retro correct step, rule-to-check table | pstack/skills/correct | adapted |
| agents/reviewer Empty Test, Defensive Interior, Swallowed Error (moved from code-review, #174) | pstack/skills/principle-test-behavior-not-implementation, pstack/skills/principle-boundary-discipline, pstack/skills/principle-fix-root-causes | adapted |
| skills/verify Performance claim row | pstack/skills/benchmark-checklist, pstack/skills/principle-explain-the-number | adapted |
| skills/pr diagram rules | pstack/skills/statechart, pstack/skills/ketchup | adapted |
| skills/verify-doc-check | pstack/skills/maintain-verification-skill | adapted |
| agents/comment-reviewer | pstack/agents/comment-sicko.md | adapted |

## cursor/plugins pstack (MIT) @ 2f87c85

| dk file | Upstream path | Changes |
|---|---|---|
| skills/unslop | pstack/skills/unslop | adapted |

## humanlayer/humanlayer (Apache-2.0) @ 99abe67..legacy

HumanLayer's default branch dropped these files in `d8197bab`; its `legacy` branch and `legacy-final` tag carry them unchanged at the pin.

| dk file | Upstream path | Changes |
|---|---|---|
| skills/research-codebase | .claude/commands/research_codebase.md | adapted |
| agents/codebase-locator, codebase-analyzer, codebase-pattern-finder | .claude/agents/codebase-locator.md, .claude/agents/codebase-analyzer.md, .claude/agents/codebase-pattern-finder.md | adapted |

## t3dotgg/tstack (MIT) @ 1085050

| dk file | Upstream path | Changes |
|---|---|---|
| skills/issue-flow/pr-wait | skills/babysit-pr/scripts/pr-wait | adapted |
| skills/code-review answer step, skills/implement, skills/issue-flow/review-bot.md bot loop, agents/reviewer, agents/comment-reviewer, agents/proof-reviewer | skills/sol-loop, skills/babysit-pr/SKILL.md | adapted |
| skills/issue-flow/ready-gate.md, skills/implement asking and Decisions taken | skills/full-send, skills/full-stop | adapted |
| skills/pr opener and title, skills/issue-flow step 6 PR open | skills/file-pr | adapted |
| skills/issue-flow/comments.md attribution, its records in after-merge.md | skills/leaving-pr-comments | adapted |
| skills/handoff pickup section | skills/takeover | adapted |
| skills/modernize | skills/modernize | adapted |
