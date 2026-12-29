import datetime

from rooms.bookings import Taken, overlapping
from rooms.db import write


def book_series(db, member, room, starts_at, ends_at, weeks):
    """Book the same time in `weeks` weeks running, all of them or none."""
    start, end = datetime.datetime.fromisoformat(starts_at), datetime.datetime.fromisoformat(ends_at)
    ids = []
    with write(db):
        for n in range(weeks):
            a, b = ((t + datetime.timedelta(weeks=n)).isoformat(timespec="minutes") for t in (start, end))
            if overlapping(db, room, a, b):
                raise Taken(f"{room} on {a[:10]}")
            ids.append(db.execute("INSERT INTO bookings (room, member, starts_at, ends_at) VALUES (?, ?, ?, ?)",
                                  (room, member, a, b)).lastrowid)
    return ids
