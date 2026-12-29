from rooms.db import write


class Taken(Exception):
    pass


def overlapping(db, room, starts_at, ends_at, but=None):
    return db.execute("SELECT 1 FROM bookings WHERE room = ? AND starts_at < ? AND ends_at > ? AND id IS NOT ?",
                      (room, ends_at, starts_at, but)).fetchone()


class Bookings:
    """Times are local wall clock, "2026-10-05T09:00"."""

    def __init__(self, db):
        self.db = db

    def create(self, member, room, starts_at, ends_at):
        with write(self.db) as db:
            if overlapping(db, room, starts_at, ends_at):
                raise Taken(room)
            return db.execute("INSERT INTO bookings (room, member, starts_at, ends_at) VALUES (?, ?, ?, ?)",
                              (room, member, starts_at, ends_at)).lastrowid

    def move(self, booking_id, starts_at, ends_at):
        with write(self.db) as db:
            room = db.execute("SELECT room FROM bookings WHERE id = ?", (booking_id,)).fetchone()["room"]
            if overlapping(db, room, starts_at, ends_at, but=booking_id):
                raise Taken(room)
            db.execute("UPDATE bookings SET starts_at = ?, ends_at = ? WHERE id = ?", (starts_at, ends_at, booking_id))

    def cancel(self, booking_id):
        with write(self.db) as db:
            db.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))

    def on(self, day):
        return self.db.execute("SELECT * FROM bookings WHERE starts_at LIKE ? ORDER BY starts_at, id",
                               (day + "%",)).fetchall()
