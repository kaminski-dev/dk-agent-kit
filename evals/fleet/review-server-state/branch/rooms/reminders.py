import datetime

from rooms.db import write
from rooms.outbox import enqueue


def recipient(directory, member):
    """The member, or whoever the directory names to stand in for them while they are away."""
    try:
        return directory.person(member).get("stand_in") or member
    except OSError:  # a reminder to the member alone is better than none
        return member


def remind(db, directory, now):
    """Queue a reminder for each booking that starts within a day, once per booking. Returns how many."""
    soon = (now + datetime.timedelta(days=1)).isoformat(timespec="minutes")
    due = db.execute("SELECT * FROM bookings WHERE starts_at > ? AND starts_at <= ? "
                     "AND NOT EXISTS (SELECT 1 FROM meta WHERE key = 'reminded:' || bookings.id) ORDER BY starts_at, id",
                     (now.isoformat(timespec="minutes"), soon)).fetchall()
    # The directory takes a second or two per person, so it is asked before the write lock is taken.
    recipients = {member: recipient(directory, member) for member in {b["member"] for b in due}}
    with write(db):
        for b in due:
            enqueue(db, recipients[b["member"]], f"{b['room']} at {b['starts_at'][11:]}",
                    f"{b['room']} is booked from {b['starts_at']} to {b['ends_at']}. Cancel it if you don't need it.")
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                       (f"reminded:{b['id']}", now.isoformat(timespec="minutes")))
    return len(due)
