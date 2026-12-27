# Third-party sources

Material adapted from these projects keeps its original license. Each adapted
file names its source and upstream commit at the top, and `upstream/` (added
with the first vendored skill) records the commit each copy was taken from.

| Source | Commit read | License | Used for |
|---|---|---|---|
| [mattpocock/skills](https://github.com/mattpocock/skills) | `4ae2317` (2026-10-31, after v1.3.2) | MIT, [mattpocock-skills.LICENSE](mattpocock-skills.LICENSE) | 21 skills in `plugins/dk` |
| [cursor/plugins: pstack](https://github.com/cursor/plugins/tree/main/pstack) | `ae5650f` (v0.15.36); `2f87c85` (2026-11-16) for `unslop` | MIT, [pstack.LICENSE](pstack.LICENSE) | `blast-radius`, `ordering-check`, `verify-doc-check`, retro's correct step and rule-to-check table, code-review's Correctness test question and its Defensive Interior and Swallowed Error entries, verify's `performance.md`, pr's diagram rules, the `comment-reviewer` agent (from Comment Sicko), `unslop` |
| [humanlayer/humanlayer](https://github.com/humanlayer/humanlayer) | `99abe67` | Apache-2.0, [humanlayer.LICENSE](humanlayer.LICENSE) | `research-codebase` and its three helper agents |
| [humanlayer/skills](https://github.com/humanlayer/skills) | `bba9d13` (2026-09-12) | MIT, [humanlayer-skills.LICENSE](humanlayer-skills.LICENSE) | the menu of visuals in `pr`, from `show-me`, taken through mattpocock/skills |
| [t3dotgg/tstack](https://github.com/t3dotgg/tstack) | `1085050` (2026-10-27) | MIT (© 2026 Theo Browne), [tstack.LICENSE](tstack.LICENSE) | `modernize`; issue-flow's `pr-wait` watcher, ready gate, PR-open fallback and comment marker; the review budget in `code-review`, `implement` and the reviewer agents; `pr`'s problem-first opener and title; `handoff`'s pickup section |

`dk-guard`, the settings fragment and `issue-flow`, apart from its tstack material, are original work. `upstream/UPSTREAM.md` lists every adapted file and whether it was changed; the kit's git history holds what changed.
