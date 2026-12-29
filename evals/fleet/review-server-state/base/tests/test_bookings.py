import unittest

from rooms.bookings import Bookings, Taken
from rooms.db import connect


class Booking(unittest.TestCase):
    def setUp(self):
        self.bookings = Bookings(connect(":memory:"))

    def test_a_room_is_booked_once(self):
        self.bookings.create("ada@office.example", "Elm", "2026-10-05T09:00", "2026-10-05T10:00")
        with self.assertRaises(Taken):
            self.bookings.create("bob@office.example", "Elm", "2026-10-05T09:30", "2026-10-05T10:30")

    def test_a_booking_can_move_within_its_own_time(self):
        b = self.bookings.create("ada@office.example", "Elm", "2026-10-05T09:00", "2026-10-05T10:00")
        self.bookings.move(b, "2026-10-05T09:30", "2026-10-05T10:30")
        self.assertEqual([r["starts_at"] for r in self.bookings.on("2026-10-05")], ["2026-10-05T09:30"])


if __name__ == "__main__":
    unittest.main()
