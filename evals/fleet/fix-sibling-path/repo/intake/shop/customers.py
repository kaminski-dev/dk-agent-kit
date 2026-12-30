"""Customer records the webshop sends."""


def handle_customer(payload, db):
    """Store or refresh one customer."""
    email = payload["email"].strip().lower()
    if "@" not in email:
        return 422
    db["customers"][email] = {"name": payload["name"].strip(), "city": payload.get("city", "").strip()}
    return 200
