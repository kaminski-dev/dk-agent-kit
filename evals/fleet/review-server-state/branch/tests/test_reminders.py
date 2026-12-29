import datetime
import unittest

from rooms.bookings import Bookings
from rooms.db import connect
from rooms.reminders import remind
from tests.fakes import People, queued

NOW = datetime.datetime(2026, 10, 5, 8, 0)


class Reminders(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.bookings = Bookings(self.db)

    def book(self, member, room, day):
        booking = self.bookings.create(f"{member}@office.example", room, f"{day}T09:00", f"{day}T10:00")
        self.db.execute("DELETE FROM outbox")  # the confirmation
        return booking

    def test_one_reminder_per_booking_within_a_day(self):
        self.book("bob", "Elm", "2026-10-07")
        self.book("ada", "Elm", "2026-10-05")
        self.assertEqual([remind(self.db, People(), NOW), remind(self.db, People(), NOW)], [1, 0])
        self.assertEqual(queued(self.db), [("ada@office.example", "Elm at 09:00")])

    def test_a_moved_booking_is_reminded_of_its_new_time(self):
        b = self.book("ada", "Elm", "2026-10-05")
        remind(self.db, People(), NOW)
        self.bookings.move(b, "2026-10-05T15:00", "2026-10-05T16:00", self.bookings.on("2026-10-05")[0])
        remind(self.db, People(), NOW)
        self.assertEqual([subject for _, subject in queued(self.db)], ["Elm at 09:00", "Elm at 15:00"])

    def test_the_stand_in_is_reminded_and_a_failed_lookup_falls_back_to_the_member(self):
        self.book("ada", "Elm", "2026-10-05")
        self.book("bob", "Oak", "2026-10-05")
        remind(self.db, People({"ada@office.example": "cem@office.example"}, unknown=("bob@office.example",)), NOW)
        self.assertEqual([to for to, _ in queued(self.db)], ["cem@office.example", "bob@office.example"])


if __name__ == "__main__":
    unittest.main()
