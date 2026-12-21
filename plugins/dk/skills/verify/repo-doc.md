# The repo's verify doc

`docs/agents/verify.md` holds only the repo's facts; everything `dk:verify` says stays out of it:

- **Stack start**: commands, required env, ports and how to move off a taken one, startup gotchas.
- **Database**: whether the stack needs one; then its name and migration tool, and how to point the stack and the integration suite at the `dk-pg` URL.
- **Stubs**: per external service, whether absence is enough or which stub to run, and what it must answer.
- **Suites**: per area, the suite a new case joins and how a case is added to it (a row of its table, a story in its harness), and the command that runs it, with whatever makes its tests fail, not skip, when the database is missing.
- **Seeding**: the scripts or SQL for test data, and their order relative to migrations.
- **History data**: where production-shaped rows come from (a generator, an anonymised snapshot) and how they reach the `dk-pg` database. Raw production data is never that source.
- **Login**: whether the API needs one; then the seeded user and password, the login endpoint, and where the access token comes from.
- **Endpoints**: route prefixes and the surfaces worth observing.
- **Browser**: frontend ports, breakpoints, the package that holds Playwright when it is not the worktree root, and the harness quirks that look like bugs.
