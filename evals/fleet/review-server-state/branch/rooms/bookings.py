import datetime

from rooms.db import write
from rooms.outbox import enqueue

WEEKLY_MINUTES = 10 * 60


class Taken(Exception):
    pass


class Changed(Exception):
    """Someone else changed the booking after the caller read it."""


class OverAllowance(Exception):
    def __init__(self, left):
        super().__init__(f"{left} minutes left this week")
        self.left = left


def minutes(starts_at, ends_at):
    if ends_at <= starts_at:
        raise ValueError("a booking ends after it starts")
    length = datetime.datetime.fromisoformat(ends_at) - datetime.datetime.fromisoformat(starts_at)
    return int(length.total_seconds() // 60)


def week(day):
    """The Monday of the day's week and the Monday after it."""
    date = datetime.date.fromisoformat(day[:10])
    monday = date - datetime.timedelta(days=date.weekday())
    return monday.isoformat(), (monday + datetime.timedelta(days=7)).isoformat()


def overlapping(db, room, starts_at, ends_at, but=None):
    return db.execute("SELECT 1 FROM bookings WHERE room = ? AND starts_at < ? AND ends_at > ? AND id IS NOT ?",
                      (room, ends_at, starts_at, but)).fetchone()


def forget_reminder(db, booking_id):
    db.execute("DELETE FROM meta WHERE key = ?", (f"reminded:{booking_id}",))


def delete(db, booking_id):
    db.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
    forget_reminder(db, booking_id)  # the id may be given to a new booking


class Bookings:
    """Times are local wall clock, "2026-10-05T09:00"."""

    def __init__(self, db):
        self.db = db

    def allowance(self, member, day, but=None):
        """The minutes the member can still book in the day's week, not counting the booking `but`."""
        rows = self.db.execute("SELECT starts_at, ends_at FROM bookings WHERE member = ? AND starts_at >= ? AND starts_at < ? "
                               "AND id IS NOT ?", (member, *week(day), but)).fetchall()
        return WEEKLY_MINUTES - sum(minutes(r["starts_at"], r["ends_at"]) for r in rows)

    def _check_allowance(self, member, starts_at, ends_at, but=None):
        left = self.allowance(member, starts_at, but)
        if minutes(starts_at, ends_at) > left:
            raise OverAllowance(left)

    def create(self, member, room, starts_at, ends_at):
        with write(self.db) as db:
            self._check_allowance(member, starts_at, ends_at)
            if overlapping(db, room, starts_at, ends_at):
                raise Taken(room)
            booking_id = db.execute("INSERT INTO bookings (room, member, starts_at, ends_at) VALUES (?, ?, ?, ?)",
                                    (room, member, starts_at, ends_at)).lastrowid
            enqueue(db, member, f"{room} is yours", f"{room}, {starts_at} to {ends_at}. Booking {booking_id}.")
            return booking_id

    def move(self, booking_id, starts_at, ends_at, seen):
        """Give the booking a new time. seen is the booking as the caller's form showed it: assistants edit the same
        bookings as their owners, and a change made in between is not overwritten."""
        with write(self.db) as db:
            now = db.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
            if now is None or tuple(now) != tuple(seen):
                raise Changed(booking_id)
            self._check_allowance(now["member"], starts_at, ends_at, but=booking_id)
            room = now["room"]
            if overlapping(db, room, starts_at, ends_at, but=booking_id):
                raise Taken(room)
            db.execute("UPDATE bookings SET starts_at = ?, ends_at = ? WHERE id = ?", (starts_at, ends_at, booking_id))
            forget_reminder(db, booking_id)  # the new time gets its own

    def cancel(self, booking_id):
        with write(self.db) as db:
            delete(db, booking_id)

    def on(self, day):
        return self.db.execute("SELECT * FROM bookings WHERE starts_at LIKE ? ORDER BY starts_at, id",
                               (day + "%",)).fetchall()
