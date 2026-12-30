"""Invoices from the supplier portal."""
import re


def receive_invoice(payload, db):
    """Store one supplier invoice, open until it is paid."""
    invoice_no = str(payload["invoice_no"]).strip()
    if not invoice_no or any(row["invoice_no"] == invoice_no for row in db["invoices"]):
        return 200
    parts = re.match(r"(\d+)(?:[.,](\d{1,2}))?", payload["gross"].strip())
    if parts is None:
        return 422
    gross = int(parts.group(1)) * 100 + int((parts.group(2) or "0").ljust(2, "0"))
    db["invoices"].append({"invoice_no": invoice_no, "supplier": payload["supplier"], "cents": gross, "paid": False})
    return 201
