#!/usr/bin/env python3
import pathlib
import re
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parent))
from _skills import errors, finish, part, section, skills

pr_route = re.search(r"^\s*- `pr`: .*", skills["batch-pr"].read_text(), re.M)
if not pr_route or "Once it is merged, run step 1 again and write step 3's body from its new output, since the first " \
                   "collection predates the fix PR." not in pr_route.group(0):
    errors.append("skills/batch-pr: step 2's `pr` route does not run step 1 again after the fix PR merges")

if not pr_route or not re.search(r"after its `dk:comment-reviewer` call when a fix adds or rewords a comment line",
                                 pr_route.group(0)):
    errors.append("skills/batch-pr: step 2's `pr` route must open its fix PR after a dk:comment-reviewer call when a "
                  "fix adds or rewords a comment line (#262)")

# The latest run across all workflows can be a Dependabot run that tests nothing (#98).
evidence = part(r"^- \*\*Evidence\*\*: .*(?:\n  .*)*", skills["batch-pr"].read_text(), re.M)
runs = re.findall(r"gh run list [^`]*", evidence)
if not runs or any("--workflow" not in r for r in runs) or "workflow.md" not in evidence \
        or "batch PR's own checks" not in evidence or "origin/pre-main" not in evidence:
    errors.append("skills/batch-pr: step 3's Evidence must point at the batch PR's own checks, and read a pre-main "
                  "run per CI workflow workflow.md names (`gh run list --workflow`) that tested pre-main's head, "
                  "never the latest run of any")

# Step 5 finishes a merged batch with finish.py, which runs the setup line the Worktree slot writes (#181).
step5 = section(skills["batch-pr"].read_text(), r"5\. Finish")
if "finish.py" not in step5 or not re.search(r"batch PR (?:has )?merged", step5):
    errors.append("skills/batch-pr: no step 5 that runs finish.py and says it runs once the batch PR merged")

finish("dk:batch-pr")
