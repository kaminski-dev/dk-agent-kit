#!/usr/bin/env python3
"""Static checks on the dk:code-review skill's prose; the checks across skills are in tests/test_skills.py."""
import importlib.util
import pathlib
import re

_spec = importlib.util.spec_from_file_location("_skills", pathlib.Path(__file__).resolve().parent / "_skills.py")
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
FRESH, errors, frontmatter, skills, agents = lib.FRESH, lib.errors, lib.frontmatter, lib.skills, lib.agents

WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
review = skills["code-review"].read_text()


def unsafe_agents(fields):
    """The problems with the tools of the agents code-review spawns; fields maps each agent to its frontmatter."""
    problems = []
    for ref in sorted(set(re.findall(r'subagent_type: "dk:([a-z][a-z-]*)"', review))):
        if ref not in fields:
            continue  # the reference check above reports it
        tools = fields[ref].get("tools")
        if tools is None:
            problems.append(f"agents/{ref}: code-review spawns it, so it needs a tools list (absent inherits Edit and Write)")
        elif WRITE_TOOLS & {t.strip() for t in tools.split(",")}:
            problems.append(f"agents/{ref}: code-review spawns it, so its tools must exclude {sorted(WRITE_TOOLS)}")
    return problems


agent_fields = {name: frontmatter(path) for name, path in agents.items()}
errors += unsafe_agents(agent_fields)
# The check itself: it read no agent from #173 to #342, since it looked for a phrase the skill had dropped.
for ref in ("reviewer", "comment-reviewer", "proof-reviewer"):
    for what, fields in (("with Edit", {"tools": "Read, Edit"}), ("without a tools line", {})):
        if not any(p.startswith(f"agents/{ref}:") for p in unsafe_agents({**agent_fields, ref: fields})):
            errors.append(f"the tools check passes agents/{ref} {what}")

# Each axis's brief has one source, the agent that runs it; the parent's prompt carries only what changes per run
# (#174: 9.3k of the skill's 16.2k characters were briefs the parent retyped, and shortened, every round).
reviewer = agents["reviewer"].read_text()
comment_reviewer = agents["comment-reviewer"].read_text()


def section(text, heading, level=2):
    m = re.search(rf"^{'#' * level} {heading}\n.*?(?=^#{{1,{level}}} |\Z)", text, re.M | re.S)
    return m.group(0) if m else ""


standards_brief, spec_brief, correctness_brief = (section(reviewer, a) for a in ("Standards", "Spec", "Correctness"))
for axis, brief in (("Standards", standards_brief), ("Spec", spec_brief), ("Correctness", correctness_brief)):
    if not brief:
        errors.append(f"agents/reviewer: has no `## {axis}` section holding that axis's brief")
baseline = section(standards_brief, "Smell baseline", 3)
for phrase in ("sub-agent prompt", "**Mysterious Name**", "**Defensive Interior**", "Break the behaviour",
               "`PR must carry: …`", "Comment wording is the Comments axis's", "CODING_STANDARDS.md"):
    if phrase in review:
        errors.append(f"skills/code-review: still carries {phrase!r}; the axis briefs live in agents/reviewer (#174)")
if not baseline or re.search(r"empty test", baseline, re.I):
    errors.append("agents/reviewer: the Standards smell baseline is missing or lists Empty Test; the Correctness brief owns it")
# pstack principle-fix-root-causes: a guard is right only when the state it handles is legitimate.
for entry in ("Defensive Interior", "Swallowed Error"):
    line = re.search(rf"^- \*\*{entry}\*\*:.*$", baseline, re.M)
    if not line or not re.search(r"state it handles is legitimate", line.group(0)):
        errors.append(f"agents/reviewer: the baseline's {entry} entry does not ask whether the state it handles is legitimate")
if not re.search(r"Whether a test can fail is the Correctness axis's question unless a documented standard rules on it",
                 standards_brief):
    errors.append("agents/reviewer: the Standards brief must hand whether a test can fail to the Correctness axis, "
                  "keeping documented test rules")
# The baseline's 713 findings were about 30% fixed, and 190 of 472 Duplicated Code findings sat in test files (#172).
for what, pattern in (("its scope: diffs over 200 changed lines", r"over 200 changed lines"),
                      ("at most two findings", r"at most two (baseline )?findings")):
    if not re.search(pattern, baseline):
        errors.append(f"agents/reviewer: the smell baseline does not name {what}")
# Duplicated Code is the only smell that applies to test files (#249).
if not re.search(r"^- \*\*Test files get Duplicated Code only\.\*\* .*every other smell leaves test files out", baseline, re.M):
    errors.append("agents/reviewer: the smell baseline must apply Duplicated Code to test files and no other smell to them")
duplicated = re.search(r"^- \*\*Duplicated Code\*\*:.*$", baseline, re.M)
if not duplicated or not re.search(r"test file[^.]*seeder, fixture builder or helper the diff adds that repeats one the "
                                   r"same package already has", duplicated.group(0)):
    errors.append("agents/reviewer: Duplicated Code does not name, for a test file, the seeder, fixture builder or helper "
                  "that repeats one the same package already has")
strays = [m.group(1) for m in re.finditer(r"^- \*\*([^*]+)\*\*:.*$", baseline, re.M)
          if m.group(1) != "Duplicated Code" and re.search(r"\btest", m.group(0), re.I)]
if strays:
    errors.append(f"agents/reviewer: {', '.join(strays)} mention tests; only Duplicated Code applies to test files")
if not re.search(r"new test file in an area whose suite `docs/agents/verify\.md` names[^.]*cite", standards_brief):
    errors.append("agents/reviewer: the Standards brief does not report a new test file in an area whose suite the "
                  "verify doc names, citing the doc (#249)")
if not re.search(r"Comment wording is the Comments axis's", standards_brief):
    errors.append("agents/reviewer: the Standards brief must leave comment wording to the Comments axis (#172)")
# The reviewer reads the standards sources and the comment policy itself, so the prompt stays short.
# A repo names its standards file as it likes, so the agents look it up (#281).
LOOKUP = (r"[Ll]ist the repo's root and the folders of the changed files[^\n]*standards file[^\n]*whatever its name"
          r"[^\n]*or the one `AGENTS\.md` names")
if not re.search(LOOKUP + r"[^\n]*every doc it links or names", standards_brief):
    errors.append("agents/reviewer: the Standards brief does not list the repo's root and the changed files' folders for "
                  "the standards file, whatever its name, or the one `AGENTS.md` names, and read every doc it links or names")
if not re.search(r"comment policy[^\n]*`AGENTS\.md`[^\n]*standards file", comment_reviewer) \
        or not re.search(LOOKUP, comment_reviewer):
    errors.append("agents/comment-reviewer: does not find the repo's comment policy itself, in `AGENTS.md` or in the "
                  "standards file it looks up as the Standards brief does")
for name, text in (("reviewer", reviewer), ("comment-reviewer", comment_reviewer)):
    if "CODING_STANDARDS.md" in text:
        errors.append(f"agents/{name}: names `CODING_STANDARDS.md`, a file the repo may call otherwise (#281)")
# The maintainer's private notes on what a repo's reviewers ask for reach Standards and Correctness (#281).
notes_step = re.search(r"^\*\*Review notes\.\*\*.*$", review, re.M)
if not notes_step or not re.search(r"`python3 -I <base directory>/review-notes`[^\n]*prints[^\n]*path", notes_step.group(0)):
    errors.append("skills/code-review: step 2 does not run review-notes for the path of the repo's private notes")
if not re.search(r"^Review notes: <", review, re.M) or not re.search(
        r"the `Review notes` line from every call that runs neither Standards nor Correctness, and from every call when "
        r"step 2 printed no path", review):
    errors.append("skills/code-review: the prompt template does not carry the `Review notes` line for Standards and "
                  "Correctness only, and only when the repo has a notes file")
if not re.search(r"`Review notes`[^\n]*[Ee]ach line of (that|the) file is a documented standard[^\n]*cite[^\n]*file",
                 section(reviewer, "The prompt")):
    errors.append("agents/reviewer: does not treat the lines of the `Review notes` file as a documented standard, cited "
                  "by file")
if not re.search(r"PR-body evidence, screenshots[^.]*is no finding[^.]*`PR must carry: …`", spec_brief):
    errors.append("agents/reviewer: the Spec brief must put criteria that need a PR (PR-body evidence, screenshots, "
                  "a test seen red) in one closing `PR must carry: …` line, not in findings (#172: 328 such findings)")
# Spec re-raised Correctness's crash on an empty period and failed load shown as empty, so round 2 ran Spec too (#221).
if not re.search(r"A runtime defect \(a crash, a failure shown as empty, an edge value\) is the Correctness axis's "
                 r"question unless the spec names that case", spec_brief):
    errors.append("agents/reviewer: the Spec brief must hand a runtime defect to the Correctness axis unless the spec "
                  "names that case (#221)")
if not re.search(r"`Scope amendment:`[^\n]*count as (asked for|requested)", spec_brief):
    errors.append("agents/reviewer: the Spec brief does not count `Scope amendment:` comments as requested work")
# The round-one prompt: a fixed template of what changes per run, at most 600 characters plus the spec reference.
prompt = re.search(r"^\*\*Prompt\.\*\*[^\n]*\n+```text\n(.*?)```", review, re.M | re.S)
prompt = prompt.group(1) if prompt else ""
if not prompt:
    errors.append("skills/code-review: step 3 does not give the round-one prompt as a ```text template under **Prompt.**")
elif len(prompt) > 600:
    errors.append(f"skills/code-review: the round-one prompt template is {len(prompt)} characters, over 600 (#174)")
for what, pattern in (("the axis and its id prefix", r"<axis>.*<prefix>"), ("the diff command", r"`git diff <fixed-point>\.\.\.HEAD`"),
                      ("the tier line", r"Tier: <tier line>"), ("the spec reference", r"Spec: <")):
    if not re.search(pattern, prompt, re.S):
        errors.append(f"skills/code-review: the round-one prompt template does not carry {what}")
for what, pattern in (("the commit list read from the fixed point", r"`git log <fixed-point>\.\.HEAD --oneline`"),):
    if not re.search(pattern, reviewer):
        errors.append(f"agents/reviewer: does not name {what}")
test_question = re.search(r"^- \*\*Test\*\*:.*$", correctness_brief, re.M)
test_question = test_question.group(0) if test_question else ""
for what, pattern in (
    ("a loose assertion", r"toBeDefined"),
    ("a call as the only assertion", r"toHaveBeenCalled"),
    ("an empty result as the only assertion", r"toEqual\(\[\]\)"),
    ("an expected value computed by the code under test", r"computed by the code under test"),
    ("a restated constant, config default or prompt string", r"constant, config default or prompt string"),
    ("assertions on data the test built", r"data the test built"),
    ("the fix", r"literal output or effect"),
    ("the cross-row exemption", r"[Cc]ross-row relations between tables"),
    ("the type-test exemption", r"compile-time type tests"),
):
    if not re.search(pattern, test_question):
        errors.append(f"agents/reviewer: the Correctness brief's **Test** question does not name {what}")
# pstack e5136d8: the two imagined edits, and two cases a list of assertion shapes misjudges.
for what, pattern in (
    ("the break-the-behaviour edit (does the test still pass?)", r"\*\*[Bb]reak the behaviour\*\*[^*]*still pass"),
    ("the change-the-internals edit (does it now fail?)", r"\*\*[Cc]hange the internals\*\*[^*]*now fail"),
    ("an absence assertion counting when paired with a presence case", r"absence assertion[^;]*paired with a presence case"),
    ("the error type as the contract", r"error type[^.]*\bcontract\b"),
    ("an exact error message as implementation", r"error message"),
):
    if not re.search(pattern, test_question):
        errors.append(f"agents/reviewer: the Correctness brief's **Test** question does not name {what}")
empty_result = re.search(r"`toEqual\(\[\]\)`[^;]*", test_question)
empty_result = empty_result.group(0) if empty_result else ""
if not re.search(r"\bwhen a subject that does nothing\b.*\breturns\b", empty_result) or not re.search(
        r"`undefined`.*`None`", empty_result):
    errors.append("agents/reviewer: the Correctness brief's **Test** question must flag an empty-result-only assertion "
                  "(`toEqual([])`) only when a subject that does nothing still returns that result, and say in the same "
                  "clause that a no-op returns `undefined` or `None` (#87: reviewers took a no-op to return [])")

# Each finding carries a stable id and a severity judged against the change's intent, and the change's author
# answers every id in a ledger over a bounded number of rounds (#125, tstack sol-loop).
# The same sentence in the reviewer and in code-review's Judge step (#112, CodeRabbit on #136).
IMPACT = re.escape("A rare path or a small cost is a nit unless its impact (data loss, security, money, a customer-visible "
                   "break) makes it a blocker or should.")
for what, pattern in (
    ("the finding line", r"`<id> \[blocker\|should\|nit\] <file>:<line> <claim>\. Fix: <fix>`"),
    ("the severity judged against the change's intent", r"against the change's intent"),
    ("a floor the brief sets overriding that scale", r"unless the brief sets a floor"),
    ("blocker as the intended case wrong", r"\*\*blocker\*\*[^\n]*intended case is wrong"),
    ("should as a real bug callers will hit", r"\*\*should\*\*[^\n]*real bug callers will hit"),
    ("nit as everything else", r"\*\*nit\*\*[^\n]*everything else"),
    ("ids prefixed as the prompt says", r"prefix the prompt gives"),
    ("old ids kept and marked in a later round", r"`resolved`[^\n]*`still open: <reason>`"),
    ("a Correctness finding citing its trigger and consequence, not a rule", r"Correctness finding[^.]*trigger[^.]*observable consequence"),
    ("severity by impact and likelihood", r"impact and likelihood"),
    ("a rare path or small cost kept a nit only when its impact is small", IMPACT),
):
    if not re.search(pattern, reviewer):
        errors.append(f"agents/reviewer: does not name {what}")
if "<!-- Adapted from cursor/plugins pstack@" not in comment_reviewer:
    errors.append("agents/comment-reviewer: lost its pstack provenance marker")
for what, pattern in (
    ("the finding line", r"`<id> \[nit\] <file>:<line> "),
    ("every finding as a nit", r"^Each finding is a `nit`"),
    ("Stale as a nit", r"^- \*\*Stale\*\*:[^\n]*`nit`"),
    # #261: the record is what the PR check trusts, and evals load only the dk plugin, where the command is missing.
    ("its last step, the record at the prompt's fixed point", r"^Your last step[^\n]*`dk-comment-review record <fixed-point>[ `]"),
    ("the report kept to its format, the record's outcome left to the check", r"report stays exactly as `## Report` lays it out"),
):
    if not re.search(pattern, comment_reviewer, re.M):
        errors.append(f"agents/comment-reviewer: does not name {what}")
# 38 stale comments labelled should forced a round each (#172); the stop condition reopens only for Correctness or Spec.
if re.search(r"`should`", comment_reviewer):
    errors.append("agents/comment-reviewer: still labels a finding `should`; every Comments finding is a nit (#172)")
# A report carries every blocker and should, at most three nits, and the rest in one "also" line (#172: 90% of
# 3,923 findings were nits, each a ledger row).
ALSO = re.escape("`also: <file>:<line> <fix>; …`")
for name, text, cap in (("agents/reviewer", reviewer, r"[Ee]very blocker and should[^.]*at most three nits"),
                        ("agents/comment-reviewer", comment_reviewer, r"at most three findings")):
    for what, pattern in (("the cap on nits", cap), ("the closing also line", ALSO)):
        if not re.search(pattern, text):
            errors.append(f"{name}: does not name {what}")
for name, text in (("agents/reviewer", reviewer), ("agents/comment-reviewer", comment_reviewer),
                   ("skills/code-review", review)):
    if re.search(r"hard violation|judgement call|\bHard\.|hard or judgement", text, re.I):
        errors.append(f"{name}: still marks findings hard or judgement call; the blocker, should or nit severity replaces it")
spawn = re.search(r"^### \d\. Spawn.*?(?=^### )", review, re.M | re.S)
if not re.search(r"`ST`.*Standards.*`SP`.*Spec.*`CO`.*Correctness.*`CM`.*Comments", spawn.group(0) if spawn else "", re.S):
    errors.append("skills/code-review: step 3 must hand each axis its id prefix (`ST`, `SP`, `CO`, `CM`), "
                  "so ids stay unique across the four reports")
steps = re.findall(r"^### (\d+)\. (.*)$", review, re.M)
answer = re.search(r"^### \d+\. Answer findings\n.*?(?=^## |\Z)", review, re.M | re.S)
answer = answer.group(0) if answer else ""
if not steps or steps[-1][1] != "Answer findings":
    errors.append("skills/code-review: its last step must be 'Answer findings'")
for what, pattern in (
    ("a ledger of id, severity and outcome", r"ledger.*id.*severity.*outcome"),
    ("the fixed outcome with evidence", r"`fixed: [^`]+`"),
    ("the disagree outcome with evidence", r"`disagree: [^`]+`"),
    ("the declined outcome", r"`declined: [^`]+`"),
    ("later rounds on the open ids and the code changed since", r"only the open ids and the code changed since"),
    ("2 rounds by default", r"\b2 rounds\b"),
    ("5 rounds for the named risk classes", r"\b5\b[^.]*security, permissions, auth, data loss or concurrency"),
    ("the diff size after each round", r"`git diff --shortstat <fixed-point>`"),
    ("growth cut first", r"cut first"),
    ("declined findings worth doing through scope intake", r"`dk:issue-flow` step 3"),
    ("severity by impact and likelihood", r"impact and likelihood"),
    ("a rare path or small cost kept a nit only when its impact is small", IMPACT),
    ("each next-round prompt carrying its own axis's ledger rows", r"its own axis's ledger rows"),
    ("each open id reaching the next round with its claim and location",
     r"\*\*Next round\*\*[^\n]*each open id's original claim and `file:line` from the report that raised it"),
    # CodeRabbit on #136, round 2 (#112): a declined nit has no issue, so the report names one only when filed.
    ("an issue number reported only for a declined finding scope intake filed",
     r"issue number of each declined finding that scope intake filed"),
):
    if not re.search(pattern, answer, re.S):
        errors.append(f"skills/code-review: its Answer findings step does not name {what}")
# A review fix's test goes where dk:verify's Bug fix row says; the ledger keeps when one is owed (#249).
fixed = re.search(r"^ *- `fixed: .*$", answer, re.M)
fixed = fixed.group(0) if fixed else ""
if not re.search(r"add one focused test that fails without the fix when the intent needs it, placed as `dk:verify`'s "
                 r"Bug fix row says", fixed):
    errors.append("skills/code-review: the ledger's `fixed` outcome does not point at dk:verify's Bug fix row for "
                  "where its test goes")
if lib.CASE_HOME.search(fixed):
    errors.append("skills/code-review: the ledger's `fixed` outcome says where a test goes; dk:verify's Bug fix row owns that")
# Review reopens only for a behaviour fix to a Correctness or Spec blocker or should, and that round runs the raising
# axis plus Correctness on the fix diff; a nit, the "also" line or any other fix ends the loop (#172: 100 of 194
# re-reviews followed only nits or a small should, and the clause that reopened on any behaviour change caused them).
next_round = re.search(r"^\d\. \*\*Next round\*\*.*$", answer, re.M)
next_round = next_round.group(0) if next_round else ""
for what, pattern in (
    ("the stop condition: a fix for a Correctness or Spec blocker or should that changed behaviour code",
     r"only while budget remains and a fix for a Correctness or Spec blocker or `should` changed behaviour code"),
    ("the round's axes: the one that raised the finding plus Correctness", r"the axis that raised [^.]*plus Correctness"),
    ("the round's diff: the fix diff", r"on the fix diff \(`git diff <last round's HEAD>`\)"),
    ("every other fix ending the loop", r"[Ee]very other fix ends the loop"),
):
    if not re.search(pattern, next_round):
        errors.append(f"skills/code-review: its **Next round** step does not name {what}")
if re.search(r"behaviour code changed since the last round|round brings only nits", answer):
    errors.append("skills/code-review: its Answer findings step still reopens review whenever behaviour code changed "
                  "since the last round; only a behaviour fix to a Correctness or Spec blocker or should does (#172)")
if not re.search(r"the rounds run, the axes each round ran", answer):
    errors.append("skills/code-review: its Answer findings report must name the axes each round ran, "
                  "so the stop condition can be checked from the report (#172)")
# A comment line a fix adds or rewords has no reviewer's record until one reads it (#259's per-line record), so it
# earns one Comments call outside the rounds; a deleted comment needs no reading (#239).
for what, pattern in (
    ("Comments rerunning once, alone, when a fix adds or rewords a comment line",
     r"Comments runs once more, alone, [^.]*fix[^.]* adds or rewords a comment line"),
    ("the Comments rerun once per review, outside the budget",
     r"Comments runs once more[^.]*once per review, outside the budget"),
    ("the Comments rerun's prompt carrying the Comments ledger rows",
     r"Comments runs once more[^.]*its prompt carrying the Comments ledger rows"),
    ("a fix that only deletes a comment earning no Comments rerun", r"only deletes a comment[^.]*no Comments rerun"),
):
    if not re.search(pattern, next_round):
        errors.append(f"skills/code-review: its **Next round** step does not name {what}")
if not re.search(r"the axes each round ran[^.]*Comments rerun", answer):
    errors.append("skills/code-review: its Answer findings report does not list the Comments rerun beside the axes "
                  "each round ran (#239)")
if not re.search(r"\*\*Also line\.\*\*[^\n]*without ledger rows", answer):
    errors.append("skills/code-review: its Answer findings step must apply each report's \"also\" line without ledger rows")

# The tier sets the review's size: PRs of 60 lines or fewer brought 0 blocking findings out of 167, and a 3-line PR
# got four reviewers and 73k output tokens (#173).
pin = re.search(r"^### 1\. Pin the fixed point\n.*?(?=^### 2)", review, re.M | re.S)
pin = pin.group(0) if pin else ""
if not re.search(r"`python3 -I <base directory>/tier <fixed-point>`", pin):
    errors.append("skills/code-review: step 1 does not run the tier script on the fixed point")
# The author settles the repeating small findings before any reviewer sees them (#172: 588 restating comments, 239
# renames, 178 drifted doc lines among 3,923 findings). It lives here, not in dk:implement, so a fanned-out
# implementer, whose brief names dk:code-review but cannot call dk:implement, reaches it too (#185).
self_pass = re.search(r"^\*\*Self-pass\.\*\*.*?(?=^\*\*Tier\.\*\*)", pin, re.M | re.S)
self_pass = self_pass.group(0) if self_pass else ""
if not self_pass:
    errors.append("skills/code-review: step 1 has no **Self-pass.** paragraph before its **Tier.** paragraph, so the "
                  "tier and the reviewers see the diff after it")
for what, pattern in (
    ("removing comments that restate the code", r"comment[^.;]*restate"),
    ("renaming in place of commenting", r"renam[^.;]*comment"),
    ("updating doc lines that name a changed symbol", r"doc line[^.;]*name[^.;]*symbol"),
    ("its condition: you wrote the change", r"you wrote the change"),
    ("a change someone else wrote left unedited", r"someone else wrote goes straight to the tier, unedited"),
    ("committed work getting it as its own commit once the checks pass", r"checks[^.;]*pass[^.;]*own commit"),
    ("uncommitted work keeping its edits in the working tree", r"uncommitted[^.]*working tree"),
):
    if self_pass and not re.search(pattern, self_pass, re.S):
        errors.append(f"skills/code-review: its **Self-pass.** paragraph does not name {what}")
# A relative fixed point (`HEAD~1`) names another commit once the self-pass commits (CodeRabbit on #196).
# A path that exists passes a bare `git rev-parse` and prints itself (CodeRabbit on #196, round 2).
if not re.search(r'`git rev-parse --verify --end-of-options "<fixed-point>\^\{commit\}"`[^.]*SHA it prints[^.]*`<fixed-point>`',
                 pin):
    errors.append("skills/code-review: step 1 does not pin the fixed point to the commit SHA `git rev-parse --verify "
                  "--end-of-options \"<fixed-point>^{commit}\"` prints, so a self-pass commit leaves a relative fixed "
                  "point where it was and a path fails before the self-pass")
spawn = re.search(r"^### \d\. Spawn the sub-agents.*?(?=^### )", review, re.M | re.S)
spawn = spawn.group(0) if spawn else ""
for what, pattern in (
    ("the small tier's one dk:reviewer call for Spec and Correctness",
     r"^- \*\*Small\*\*: one `dk:reviewer` call carrying the Spec and Correctness prompts"),
    ("the standard and risky tiers' three dk:reviewer calls",
     r"^- \*\*Standard\*\* and \*\*risky\*\*: Standards, Spec and Correctness, each its own `dk:reviewer` call"),
    ("the Comments axis running, in every tier, only when the diff adds a comment line",
     r"^- \*\*Comments\*\*, in every tier: [^\n]*only when the diff adds a comment line"),
):
    if not re.search(pattern, spawn, re.M):
        errors.append(f"skills/code-review: step 3 does not name {what}")
if not re.search(r"\*\*Budget\.\*\*[^\n]*small tier, 1 round", answer):
    errors.append("skills/code-review: its budget does not give the small tier one round")
if not re.search(r"Report the tier line, the rounds run", answer):
    errors.append("skills/code-review: its Answer findings report does not state the tier")
aggregate = re.search(r"^### \d\. Aggregate\n.*?(?=^### )", review, re.M | re.S)
aggregate = aggregate.group(0) if aggregate else ""
if not re.search(r"left out[^.]*heading[^.]*why", aggregate):
    errors.append("skills/code-review: step 4 does not give an axis left out its heading and the reason")
# A parent that rewrote the also line as prose bullets left id-less finding lines (#172 comment on the eval).
if not re.search(r"`also:` and `PR must carry:` lines verbatim", aggregate):
    errors.append("skills/code-review: step 4 does not keep each report's `also:` and `PR must carry:` lines verbatim")
# A Correctness or Spec fix that changed behaviour code stays open until a reviewer marks it resolved, so a blocker
# fixed in the last round the budget allows ends Stuck, not Done (#167 round 2, CO9); every other fixed id closes with
# its ledger outcome, or a small-tier fix and a fixed Standards should ended every review Stuck (SP1, CO2).
for what, pattern in (
    ("an open id as a Correctness or Spec fix that changed behaviour code, until a reviewer marks it resolved",
     r"[Aa]n open id is a Correctness or Spec blocker or should whose fix changed behaviour code, until a reviewer "
     r"marks it `resolved`"),
    ("every other id closing with its ledger outcome", r"every other id closes with its ledger outcome"),
    # the small tier's extra round runs the raising axis plus Correctness, as every later round does (CO10, SP5)
    ("the small tier's one extra round when the stop condition opens it",
     r"\*\*Budget\.\*\*[^\n]*small tier, 1 round plus one more when the stop condition opens it"),
):
    if not re.search(pattern, answer):
        errors.append(f"skills/code-review: its Answer findings step does not name {what}")
if not re.search(r"^Ledger: <", prompt, re.M):
    errors.append("skills/code-review: the prompt template has no `Ledger:` line for a later round's ledger rows")

# The Proof axis (#225): a fresh reviewer gets the claim and the evidence and asks how the evidence could pass with the
# change broken, since no other reviewer reads the evidence.
proof_reviewer = agents["proof-reviewer"].read_text() if "proof-reviewer" in agents else ""
if not proof_reviewer:
    errors.append("agents/proof-reviewer: missing; dk:code-review's Proof axis runs as `dk:proof-reviewer`")
for what, pattern in (
    ("its one question: how the evidence could pass with the change broken",
     r"how could this evidence come out the same with the change broken"),
    ("a control run that already passes, or fails for another reason", r"control run that already passes[^\n]*fails for a reason other than the bug"),
    # A refactor's control and change are meant to print the same: its proof is the caught mutation (#224).
    ("the failing-control check scoped to a claim that needs one, a refactor judged by its caught mutation",
     r"control run that already passes[^\n]*a claim whose proof needs a failing control[^\n]*refactor[^\n]*caught mutation"),
    ("a real path replaced by a stub or mock the evidence does not name", r"stub or mock[^\n]*evidence not saying so"),
    ("a scenario that stops before the behaviour the issue describes", r"scenario that stops before the behaviour the issue describes"),
    ("an owed proof row missing from the evidence", r"proof row owed by the diff and missing from the evidence"),
    ("a test or comparison that cannot fail", r"test or comparison that cannot fail"),
    ("evidence captured on a commit other than the head", r"evidence captured on a commit other than the head"),
    ("per finding, the way the evidence could pass with the change broken", r"[Ee]ach finding names the way the evidence could pass with the change broken"),
    ("the fix as a better proof, never a sentence explaining the old one", r"better proof, never a sentence explaining the old one"),
    # A gap one run leaves and another run closes is no hollow proof (#225's eval runs: a `should` on such a gap).
    ("the evidence judged as a whole, a gap another run covers being a nit at most",
     r"evidence as a whole[^.]*another run in the evidence catches[^.]*nit at most"),
    ("the review's finding line", r"`<id> \[blocker\|should\|nit\] <file>:<line> <claim>\. Fix: <fix>`"),
    ("a clean report in one line", r"clean[^\n]*one line"),
    ("a PR's Evidence section as the evidence for someone else's PR", r"PR's Evidence section"),
    ("old ids kept and marked in a later round", r"`resolved`[^\n]*`still open: <reason>`"),
    ("the other axes' cap: every blocker and should, at most three nits", r"[Ee]very blocker and should[^.]*at most three nits"),
    ("the closing also line", re.escape("`also: <file>:<line> <fix>; …`")),
    # The self-pass commits after dk:verify, so its evidence is one comment-only commit behind the head (#225, CO2).
    ("commits since the evidence that touch only comments or docs accepted",
     r"other than the head, unless every commit since touches only comments or docs"),
):
    if proof_reviewer and not re.search(pattern, proof_reviewer):
        errors.append(f"agents/proof-reviewer: does not name {what}")
if proof_reviewer and (tools := frontmatter(agents["proof-reviewer"]).get("tools")) is not None \
        and WRITE_TOOLS & {x.strip() for x in tools.split(",")}:
    errors.append(f"agents/proof-reviewer: its tools must exclude {sorted(WRITE_TOOLS)}")
for what, pattern in (
    ("the Proof axis in the standard and risky tiers, one dk:proof-reviewer call when the change has evidence",
     r"^- \*\*Proof\*\*, in the standard and risky tiers: one `dk:proof-reviewer` call, only when the change has evidence"),
    ("Proof's id prefix", r"`PF` for Proof"),
):
    if not re.search(pattern, spawn, re.M):
        errors.append(f"skills/code-review: step 3 does not name {what}")
if not re.search(r"^Evidence: <", prompt, re.M):
    errors.append("skills/code-review: the prompt template has no `Evidence:` line for the Proof call")
spec_step = re.search(r"^### 2\. .*?(?=^### 3)", review, re.M | re.S)
spec_step = spec_step.group(0) if spec_step else ""
for what, pattern in (
    ("the evidence of your own change: the file dk:verify wrote", r"`\$RUN/evidence\.md`"),
    ("the evidence of someone else's PR: its Evidence section", r"someone else's PR[^.]*Evidence section"),
    ("no evidence yet leaving the Proof axis out", r"no evidence[^.]*Proof[^.]*left out|Proof[^.]*left out[^.]*no evidence"),
):
    if not re.search(pattern, spec_step):
        errors.append(f"skills/code-review: step 2 does not name {what}")
if not re.search(r"`## Comments` and `## Proof` headings|`## Comments`[^.]*`## Proof`", aggregate):
    errors.append("skills/code-review: step 4 does not report the Proof axis under its own `## Proof` heading")
for what, pattern in (
    ("Proof rerunning once, alone, on the reworked evidence after one of its findings is answered",
     r"Proof[^.]*once more, alone, on the reworked evidence, after one of its own blockers or shoulds is answered"),
    ("a Proof blocker or should that stands meaning the change is not verified",
     r"Proof blocker or should that stands[^.]*not verified"),
):
    if not re.search(pattern, answer):
        errors.append(f"skills/code-review: its Answer findings step does not name {what}")

# The ready gate's proof condition names an open Proof finding, so a proof only its author checked cannot pass it.
gate = (lib.DK / "skills" / "issue-flow" / "ready-gate.md").read_text()
if not re.search(r"^- your proof[^\n]*no Proof \(`PF`\) blocker or should stands", gate, re.M):
    errors.append("skills/issue-flow/ready-gate.md: its proof condition does not name an open Proof (`PF`) blocker or should")
if not re.search(r"`\$RUN/evidence\.md`[^.]*`dk:code-review`[^.]*Proof", skills["verify"].read_text()):
    errors.append("skills/verify: step 6 does not write its evidence to `$RUN/evidence.md` for `dk:code-review`'s Proof axis")

if FRESH in review:
    errors.append(f"skills/code-review: launches named agent types, which never fork; it skips the {FRESH} line")

lib.finish("dk:code-review")
