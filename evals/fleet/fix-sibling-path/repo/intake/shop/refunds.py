"""Refunds the webshop reports, stored as credit notes."""
import re


def handle_refund(payload, db):
    """Store one refund as a negative amount on its order."""
    reference = str(payload["refund_id"]).strip()
    if not reference or any(row["reference"] == reference for row in db["credit_notes"]):
        return 200
    found = re.match(r"(\d+)(?:[.,](\d{1,2}))?", payload["amount"].strip())
    if found is None:
        return 422
    cents = int(found.group(1)) * 100 + int((found.group(2) or "0").ljust(2, "0"))
    db["credit_notes"].append({"reference": reference, "order": payload["order"], "cents": -cents})
    return 201
