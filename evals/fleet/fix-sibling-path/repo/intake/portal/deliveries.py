"""Delivery notices from the supplier portal."""
import datetime


def receive_delivery(payload, db):
    """Store the day a delivery is due; a later notice replaces an earlier one."""
    try:
        day = datetime.date.fromisoformat(payload["due"])
    except ValueError:
        return 422
    db["deliveries"][payload["delivery_no"]] = {"supplier": payload["supplier"], "due": day.isoformat()}
    return 201
