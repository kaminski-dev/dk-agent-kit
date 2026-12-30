import datetime
import logging

log = logging.getLogger(__name__)

NOTICE = datetime.timedelta(days=7)


def due(subscriptions, today):
    """The subscriptions to remind today: running, renewing within the notice, and not reminded of that date yet."""
    return [s for s in subscriptions
            if s.paused_on is None and today <= s.renews_on <= today + NOTICE and s.reminded_for != s.renews_on]


def day_label(day, today=None):
    """"14 November", with the year when it is not this one."""
    today = today or datetime.date.today()
    label = f"{day.day} {day:%B}"
    return label if day.year == today.year else f"{label} {day.year}"


def text(subscription, today=None):
    return (f"Your {subscription.plan} plan renews on {day_label(subscription.renews_on, today)}. "
            "Pause or cancel it on your account page before then.")


def send_due(store, gateway, today):
    """Remind everyone who is due. One owner's failed mail does not hold up the others; it is tried again next round."""
    sent = 0
    for s in due(store.all(), today):
        try:
            gateway.send(s.owner, f"Your {s.plan} plan renews soon", text(s, today))
        except OSError as e:
            log.warning("subscription %s: no reminder sent: %s", s.id, e)
            continue
        store.mark_reminded(s.id, s.renews_on)
        sent += 1
    return sent
