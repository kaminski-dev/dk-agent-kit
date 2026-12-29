"""Payments the bank reports. The bank sends whole cents."""


def handle_payment(payload, db):
    db["payments"].append({"reference": payload["reference"].strip(), "cents": int(payload["cents"])})
    return 201
