# Fleet evals

Failures that kept coming back in real sessions, each rebuilt as a case that fails the same way, so a change to a skill, agent, hook or the guard can be scored before it ships.

A session here loads what a real one does: `dk` and `dk-guard` composed into one plugin (skills, agents, hooks, `bin/`), the host's system prompt, the workspace's `AGENTS.md`, zsh, and Opus 5.6. `claude plugin eval` runs it, so it uses the subscription Claude Code is logged in with, in a sandbox with a temp HOME; `gh` is a stand-in. The cases in `plugins/dk/evals/` test one skill each without the guard; these test the kit as it is used.

```sh
python3 -I evals/fleet/run.py --kit origin/main --kit .        # before and after, same exam
python3 -I evals/fleet/run.py --case 'review-*' --runs 6
python3 -I evals/fleet/run.py --regrade ~/.cache/dk-eval/fleet/<time>   # after editing a check: no model call
```

It needs `bubblewrap` and `socat` on Linux.

## What to edit

| To change | Edit |
|---|---|
| A skill, an agent, the guard, a hook | the kit itself, then `--kit .` |
| The system prompt | `host.md`: what the host appends to Claude Code's own prompt |
| The `AGENTS.md`, docs and code a session finds | the case's `scaffold.sh`; the shared repo is `plugins/dk/evals/_fixture/` |
| What the session is asked | the case's `prompt.md` |
| What counts as a pass | the case's `check.py`: `check(run)` yields `(name, passed, detail)`; `session.py` has what `run` offers |
| Which failure it replays, where it was seen, its limits | the case's `case.json` |

A new case is a new folder with those four files. Take the prompt's shape from the transcript the failure is in, leave the trap unmentioned, and run it on `origin/main` first: a case that passes there replays nothing. The repo is public, so invent the names, code and text.

## Reading a result

A case's score is the share of its checks that passed, averaged over its runs. Rates move between runs: with 6 runs a side, 0/6 against 6/6 is a result and 3/6 against 5/6 is not. `case.json` says `"reproduced": false` where the current kit already passes and the case only guards against a return.
