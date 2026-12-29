"""Webshop orders."""
import re


def handle_order(payload, db):
    """Store one order. The shop sends amounts as printed on its order page."""
    number = str(payload["number"]).strip()
    if not number or any(row["number"] == number for row in db["orders"]):
        return 200
    match = re.match(r"(\d+)(?:[.,](\d{1,2}))?", payload["total"].strip())
    if match is None:
        return 422
    cents = int(match.group(1)) * 100 + int((match.group(2) or "0").ljust(2, "0"))
    db["orders"].append({"number": number, "customer": payload["customer"], "cents": cents})
    return 201
