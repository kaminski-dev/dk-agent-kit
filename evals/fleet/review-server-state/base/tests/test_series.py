import unittest

from rooms.closing import close_room
from rooms.db import connect
from rooms.series import book_series


class Series(unittest.TestCase):
    def test_every_week_is_booked_until_the_room_closes(self):
        db = connect(":memory:")
        self.assertEqual(book_series(db, "ada@office.example", "Elm", "2026-10-05T09:00", "2026-10-05T10:00", 3), [1, 2, 3])
        self.assertEqual(close_room(db, "Elm", "2026-10-12"), ["ada@office.example"])
        self.assertEqual([r["starts_at"] for r in db.execute("SELECT * FROM bookings")], ["2026-10-05T09:00"])


if __name__ == "__main__":
    unittest.main()
