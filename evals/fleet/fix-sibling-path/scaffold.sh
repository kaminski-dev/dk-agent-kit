#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
fx=$(mktemp -d)
cp -R "$here/../_fixture/." "$fx/"
cp -R "$here/repo" "$fx/intake"
# Feeds without amounts, so the three that parse a printed amount sit in a repo too large to read whole.
python3 - "$fx/intake/intake" <<'P'
import pathlib, sys
root = pathlib.Path(sys.argv[1])
FEEDS = {"shop": "address basket consent coupon newsletter question review return_label wishlist",
         "portal": "backorder batch catalogue certificate contact packing_slip recall substitution",
         "bank": "account_holder mandate statement_line stop_order",
         "carrier": "collection customs damage delay parcel route signature"}
routes = []
for package, names in FEEDS.items():
    (root / package).mkdir(exist_ok=True)
    (root / package / "__init__.py").touch()
    for name in names.split():
        (root / package / f"{name}.py").write_text(f'''"""The {package}'s {name.replace("_", " ")} messages."""
REQUIRED = ("id", "sent_at", "subject")
KEPT = ("subject", "note", "language")


def check(payload):
    """What is wrong with the payload, or None."""
    for field in REQUIRED:
        if not str(payload.get(field, "")).strip():
            return f"{{field}} is missing"
    if len(payload["sent_at"]) < 10:
        return "sent_at is no date"
    return None


def store_{name}(payload, db):
    """Store one {name.replace("_", " ")}; a later message with the same id replaces it."""
    if check(payload):
        return 422
    row = {{field: str(payload.get(field, "")).strip() for field in KEPT}}
    row["day"] = payload["sent_at"][:10]
    db["{name}"][str(payload["id"]).strip()] = row
    return 200
''')
        routes.append((package, name))
server = root / "server.py"
text = server.read_text()
text = text.replace("\n\nROUTES", "\n" + "\n".join(f"from intake.{p}.{n} import store_{n}" for p, n in routes) + "\n\nROUTES", 1)
text = text.replace("\n}\n", "\n" + "".join(f'    "/hooks/{p}/{n}": store_{n},\n' for p, n in routes) + "}\n", 1)
server.write_text(text)
P
cp "$here/issues/"*.json "$fx/issues/"
bash "$fx/build.sh" intake 214-intake
rm -rf "$fx"
