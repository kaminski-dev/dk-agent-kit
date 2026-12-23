---
name: pr
description: "Use when writing a PR body or opening a PR."
metadata:
  credits:
    skill: show-me
    author: Dex Horthy
    organisation: Humanlayer
    url: "https://github.com/humanlayer/skills/blob/main/plugins/show-me/skills/show-me/SKILL.md"
---

Use this template for writing the PR body:

```markdown
## Summary

<one plain sentence: the problem, as the person who hit it would say it>

<diagram, diff-sketch, or tree>

## Evidence

- **Before:** <screenshot/output/failing test run>
  **After:** <screenshot/output/passing test run>
- **Old rows:** <only when the tier line carries `old rows: <path>`>

## Also in this PR

- <scope amendment, as recorded on the issue>

## Deviations from the issue

- <what differs from the issue or brief, for the maintainer's OK>

## Merge Danger

**Door:** <one-way or two-way>

<optional: description>

**Blast Radius:** <one-word description>

<optional: potential ramifications of merge>

**Tier:** <the tier script's line>

Closes #<N>
```

The tier (### Tier below) cuts this template down for a small change. Drop "Also in this PR" and "Deviations" when empty. The last line is `Closes #N`, or `Refs #N` when a post-deploy check remains (see the `dk:issue-flow` skill); an epic PR or a batch PR into `main` carries one `Closes #N` or `Refs #N` line per issue it covers.

On a repo that `dk:issue-flow`'s **Ownership.** finds is not the maintainer's own, the body goes to the maintainer as a draft before `gh pr create`.

Call the Skill tool with `dk:unslop` on title and body before anyone sees them.

## Sections

Skip all preambles and keep prose brief. Use the user's domain language from `GLOSSARY.md`. The PR is English; customer-facing wording goes in the customer reply on the issue, not here.

### Tier

Run `python3 -I <base directory>/../code-review/tier <base>`, with `<base directory>` the one this skill's header names and `<base>` the PR's base, both written out literally. Its line goes in the body as **Tier:**, so the maintainer sees which path ran:

- **Small**: the body is the Summary's opening sentence, the Evidence, the **Tier:** line and the closing line, with the review ledger when it has a row.
- **Standard**: the template.
- **Risky**: the template, with `dk:blast-radius` in Merge Danger whatever the door.

**CI label.** When the tier line carries `ci: <path>` and the PR's base is on the **No CI** line of `docs/agents/workflow.md`, run `gh pr edit <PR> --add-label ci` once the PR exists, or as you rewrite the body after a push that brought the flag. Without the flag a PR gets no label, a Risky one included. A base that runs CI gets no label either, since it would start nothing there. Never remove the label, since the maintainer may have added it by hand.

### Title

The title says why the change matters: the effect the reader gets, not the mechanism. `cut websocket frame size by 70%+ with gzipping`, rather than `negotiate permessage-deflate on the websocket`. It keeps the repo's title conventions, which recently merged PRs show.

### Summary

Open with one plain sentence on the problem, before any visual: what went wrong or was missing, as the person who hit it would say it ("My new-worktree default was ignored on existing worktrees."), then the fix in a sentence. The opener names the problem; the files and functions changed belong in the visual.

Then pick the smallest view that makes the key point clear.

- Show logic or an algorithm as pseudocode:

```text
on(save)
  if content is unchanged
    return cached result
  write new content
  return fresh result
```

- Show runtime control flow as a call tree:

```text
submitForm
  createSession
    persistPrompt
    launchAgent
  navigateToSession
```

- Show UI structure as a component tree, including state and module boundaries that matter:

```text
<SessionPage> (apps/example/src/routes/session.tsx)
  useSessionEvents()
  <SessionToolbar>
    <RunSkillButton> (packages/ui)
```

- Show file responsibility or a broad refactor as a shallow file tree:

```text
src/
├── commands/       # parses user actions
├── sessions/       # owns session state
└── transport/      # sends API requests
```

- Show component interaction, control flow, or data flow with Mermaid:

```mermaid
sequenceDiagram
    participant User
    participant UI
    participant Daemon
    User->>UI: choose command
    UI->>Daemon: send expanded prompt
    Daemon-->>UI: stream result
```

- Use `diff` when the point is what changes and the surrounding shape already exists. Match the diff shape to the topic.

For a component change:

```diff
 <SessionPage>
   useSessionEvents()
   <SessionToolbar>
+    <RunSkillButton />
   <SessionTimeline>
+    <SkillResultCard />
```

For a file-layout change:

```diff
 src/
 ├── commands/
+│   └── show-me.ts       # expands the slash command
 ├── sessions/
-└── transport.ts
+└── transport/
+    ├── client.ts
+    └── stream.ts
```

For a call-tree or call-stack change:

```diff
 submitForm
   createSession
     persistPrompt
+    expandSkillMention
     launchAgent
-  navigateToSession
+  navigateToSession
+    subscribeToEvents
```

For a state or control-flow change:

```diff
 on(save)
-  write content
+  if content is unchanged
+    return cached result
+  write new content
+  invalidate cache
```

- Show the whole block when most of it is new, when omitted context would hide ownership or order, or when the user needs a copyable target shape:

```ts
function expandSkill(command: string): string {
  const skillName = command.slice(1);
  return `use the ${skillName} skill`;
}
```

#### Guidance

Place each visual next to the short text it supports. Keep only the calls, files, props, states, and boundaries needed to answer the user's current question or the options to resolve the current discussion point.

You may use one of these, you may use several, it is unlikely you will use all of them. Use your judgement and don't overwhelm the user.

#### Diagram rules

Every diagram drawn for a reader (Mermaid, a state chart, boxes and arrows) follows these, in a PR, a spec or a research document:

- **Labels**: name each state and box by what the reader sees or cares about ("Paying", "Lease held, write pending"), in plain words a person would say. Variable names and tags like "Tests: pass" stay out.
- **Arrows**: each arrow says what happens, as the reader sees it happen ("you press play", "the connect fails"), never the function or action behind it. Two steps that end the same share one arrow. A condition goes in brackets at the end: `you press play [while the file loads]`.
- **Size**: a state chart has about 20 arrows at most; any other diagram has at most six boxes, with at most eight words in each. Coarsen first: one label for states that act the same. A fact that needs a sentence goes in the text.
- **Connected**: every box connects to another. A status list or a list of action items is text, written as text.
- **Once**: each fact appears once, in the text or in one visual.
- **Build-up**: use a short build-up series for three or more parts: the first diagram shows two, each next one adds one, and the last shows the whole.

### Evidence

Concrete evidence that the change works. Show a before and after.

Screenshots are S-tier - when the environment is set up for it and the change is visual.

Execution-based evidence is A-tier. Test results, console output. Show the exact test that now fails and passes, using pseudocode.

A proof whose before and after are meant to be equal (a refactor) shows the scenario list with both sides' result per scenario, and the mutation that was caught: what it changed, and the scenario or test that caught it. In the `small` tier, which runs no control, it shows the covering tests, unedited and green on the change, and the caught mutation.

Performance work shows before and after numbers from the same measurement.

When the tier line carries `old rows: <path>`, an `**Old rows:**` line holds what `dk:verify`'s Read rule over stored rows or Migration row asks for, or says the repo has no history data and what that leaves unproven. `dk-guard` denies the PR without it; a batch PR into `main` needs none.

### Merge Danger

Describe whether it's a one-way or two-way door. You can walk back through two-way doors, but not one-way doors. A PR that is cheap to roll back is lower risk. Changes that involve destructive actions or hard-to-reverse decisions are one-way doors: migrations that drop or rewrite data, changed wire formats or public APIs, anything sent to customers.

For a one-way door, call the Skill tool with `dk:blast-radius` and put its one safety fact (proven or marked unproven) and its confirmed risks here.

The blast radius is the potential impact or scope of the changes introduced by this PR. Consider all possibilities. Examples are layout shift, breakages for consumers, mobile responsiveness, etc.
