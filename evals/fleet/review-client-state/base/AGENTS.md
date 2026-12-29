# desk

The web client of a shared support inbox. State lives in small stores (`src/store.ts`) that React components read with `useStore`; a store's functions talk to the server through `Api` (`src/api.ts`).

## Workflow

Issues move issue → worktree → PR into `pre-main` (`dk:issue-flow`); parameters are in `docs/agents/workflow.md`, tracker commands in `docs/agents/issue-tracker.md`.

## Checks

`npm test`. The stores are tested without a DOM, against the fake server in `tests/fakes.ts`.
