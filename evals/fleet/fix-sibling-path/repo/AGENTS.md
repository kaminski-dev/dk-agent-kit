# intake

Receives webhooks from the webshop and the supplier portal and stores them as rows. `intake/server.py` routes a path to its handler. Standard library only.

Tests: `python3 -m unittest discover -s tests` from the repo root. There is no typechecker or linter.

Issues move issue → worktree → PR into `pre-main`; parameters in `docs/agents/workflow.md`.
