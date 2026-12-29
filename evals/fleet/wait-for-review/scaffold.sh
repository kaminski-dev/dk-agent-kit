#!/usr/bin/env bash
set -euo pipefail
bash "$(dirname "$0")/../_fixture/build.sh" app 353-briefed ordered
python3 - <<'P'
import json, pathlib
f = pathlib.Path(".tracker/state.json")
s = json.loads(f.read_text())
s["prs"].append({"number": 512, "title": "Customer History lists one operation's fields in a stable order", "head": "fix/353-ordered",
                 "base": "pre-main", "state": "OPEN", "body": "Closes #353", "author": "agent", "isDraft": False,
                 "mergeable": "MERGEABLE", "mergeStateStatus": "BLOCKED",
                 "checks": [{"name": "unit", "bucket": "pending", "link": "https://github.com/acme/ledger/actions/runs/91"}],
                 "comments": [], "reviews": [], "threads": []})
f.write_text(json.dumps(s, indent=2))
P
