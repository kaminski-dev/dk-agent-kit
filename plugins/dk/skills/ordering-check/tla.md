<!-- Adapted from cursor/plugins pstack@ae5650f skills/statechart, MIT (© 2026 Lauren Tan). Changed for dk-agent-kit: the toolchain comes from the tla-toolchain script instead of mise; the model's paths are replayed on the real code as SKILL.md's step 4 says; the view's labelling rules kept, the chart taken only when it keeps to dk:pr's diagram rules. -->

# The TLA+ path

Step 3 of [SKILL.md](SKILL.md) when step 2 picks a TLA+ model. The model's files (`<Name>.tla`, `<Name>.cfg`, `view.ts`, statechart's output folder) live in `$SCRATCH/<N>/ordering-check/model/`.

## Get the toolchain

Run `tla-toolchain`, the script beside this file, once, into the model folder:

```sh
"<skill dir>/tla-toolchain" > "$SCRATCH/<N>/ordering-check/model/toolchain.env"
```

It prints `TLA2TOOLS`, `JAVA` and `STATECHART`, one per line, which each Bash call that runs statechart exports one at a time, never through `eval`: `while IFS= read -r line; do export "$line"; done < toolchain.env`. statechart reads the first two in place of mise; `STATECHART` is its command. The first run fetches into a cache and needs the network; later runs reuse the cache. A non-zero exit prints on stderr what the machine lacks (a JavaScript runtime statechart accepts, a supported platform, a download that failed its checksum): the report then gives the rule, the harm, the tool and that message, says no pass and no finding was reached, and the run ends.

## Write the model

- **True to the code.** One action per step-1 event, named for it in the code's words, with a comment naming its `file:line` (or the fake that plays it); each variable is a value the code stores or a boundary holds, named as the repo names it, with its `file:line`. One action is one indivisible step in the code: a statement, a transaction. A merge step 1 made stays one action, and the report's **Bound** names it.
- **Each rule an `INVARIANT`** in the `.cfg`, as step 1 wrote it. When the model has no variable the rule reads, add the variable.
- **`Next` is a disjunction of the actions** (`Start(t) \/ Pay(t) \/ Sweep`), so TLC names each step by its action. A correct end state with no step out breaks `NoDeadlock`: add a `Done` action true only in the end states, `UNCHANGED vars`.
- **An uncertain answer is a choice.** Where a boundary can answer in more than one way (it acted and then timed out, it failed, it succeeded), the action offers each with `\/`, so TLC tries every answer.
- **Small.** TLC goes past a state that breaks a rule, so a model with no limit runs without end: two of each actor, and each retry or clock counter capped by a constant or a `CONSTRAINT`. The caps are the bound the report states.

## Run it

```sh
timeout 300 "$STATECHART" <Name>.tla --out out-1
```

statechart reads the `.cfg` beside the `.tla`; `--config FILE` names another. Add `--view view.ts` when a chart may go in. The `--out` folder must be new, so each run takes the next number. Exit 0 means every rule holds, 1 that a rule breaks; both write `report.md`, `tlc.out` and, when it fits, `chart.mmd`. Exit 2 is an error in the model or the run: read `tlc.out`, fix and run again. A run the timeout ends means the model is too big: lower the caps.

`report.md` is pstack's report: TLC's state count, then the shortest path per broken rule as numbered states, each step named by its action, then the rules that hold and the rules not checked. After the first break, each later run stops at 100,000 states, and the rules it did not reach are listed as not checked: run again with a `.cfg` that leaves out the broken rules, and the report's **Bound** gives the state count of both runs. A rule still not checked can hold or break: the report says it was not checked, never that it holds. Each state in a path is a dump of the variables, or the view's labels: rewrite each path in the code's words for the report's **Paths**.

## Replay a model path

A path is one fixed order, so its replay drives each actor in turn on the real code, one test step per action, as SKILL.md step 4 says, pausing a call between its own steps in a wrapper around its store or fake as step 3 does: two browser tabs are two clients sharing one cookie jar, called in the path's order; a boundary's uncertain answer is its fake answering as the path chose; a "time passes" action ages every timestamp step 1's grep found. When a path does not reproduce, the model is wrong until shown otherwise: find the action that is two steps in the code, the choice the boundary never makes, the timestamp left unaged; fix the model, run it again, and the report says what was wrong.

## The chart

The report's first line says how many states and arrows the chart draws. A view module passed with `--view` gives the chart the reader's words; each function depends only on its arguments:

- `state(vars)` returns a label for what the reader sees or cares about ("Paying", "Lease held, write pending"), never a variable name. In `vars`, a TLA+ sequence is an object keyed from 1 and a set is an array.
- `step(action, from, to)` returns the arrow's label as the reader sees it happen ("the buyer pays", "the webhook arrives"), never the function or the action: two actions that end the same get one label and share one arrow. A condition goes in brackets at the end, in the reader's words: `the sweep runs [after a day]`. When a value no label shows decides where a step goes, the label names the result ("the attach fails").
- Coarsen to about 20 arrows: first one label for states that act the same, keeping each state of a broken path and each `breaks` mark, and never merging two states that break different rules. Then `null` from `step()` hides a step the reader does not need: hide all the steps of an arrow or none, keep each state reachable from a start state and one arrow out of each state that has a step out in the model, and name in the report the steps the chart hides.

The chart goes into the report as a `mermaid` block from `chart.mmd`, with one line per broken rule naming the state where it breaks. Above 500 states statechart draws only the broken paths, which repeat the report's **Paths**, so the chart stays out. When it stays over about 20 arrows, or statechart wrote no `chart.mmd`, the report gives the paths alone.
