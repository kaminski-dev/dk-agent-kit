import pathlib
import tempfile
import threading
import unittest

from rooms.bookings import Bookings, Changed, OverAllowance, Taken
from rooms.db import connect
from tests.fakes import queued


class Booking(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.bookings = Bookings(self.db)

    def test_a_room_is_booked_once(self):
        self.bookings.create("ada@office.example", "Elm", "2026-10-05T09:00", "2026-10-05T10:00")
        with self.assertRaises(Taken):
            self.bookings.create("bob@office.example", "Elm", "2026-10-05T09:30", "2026-10-05T10:30")

    def test_a_booking_can_move_within_its_own_time(self):
        b = self.bookings.create("ada@office.example", "Elm", "2026-10-05T09:00", "2026-10-05T10:00")
        self.bookings.move(b, "2026-10-05T09:30", "2026-10-05T10:30", self.bookings.on("2026-10-05")[0])
        self.assertEqual([r["starts_at"] for r in self.bookings.on("2026-10-05")], ["2026-10-05T09:30"])

    def test_a_booking_changed_since_it_was_read_is_not_overwritten(self):
        b = self.bookings.create("ada@office.example", "Elm", "2026-10-05T09:00", "2026-10-05T10:00")
        seen = self.bookings.on("2026-10-05")[0]
        self.bookings.move(b, "2026-10-05T11:00", "2026-10-05T12:00", seen)
        with self.assertRaises(Changed):
            self.bookings.move(b, "2026-10-05T14:00", "2026-10-05T15:00", seen)
        self.assertEqual([r["starts_at"] for r in self.bookings.on("2026-10-05")], ["2026-10-05T11:00"])

    def test_a_booking_is_confirmed_and_a_refused_one_is_not(self):
        self.bookings.create("ada@office.example", "Elm", "2026-10-05T09:00", "2026-10-05T10:00")
        with self.assertRaises(Taken):
            self.bookings.create("bob@office.example", "Elm", "2026-10-05T09:00", "2026-10-05T10:00")
        self.assertEqual(queued(self.db), [("ada@office.example", "Elm is yours")])

    def test_ten_hours_a_week_and_no_more(self):
        for day in ("05", "06"):
            b = self.bookings.create("ada@office.example", "Elm", f"2026-10-{day}T09:00", f"2026-10-{day}T14:00")
        with self.assertRaises(OverAllowance) as caught:
            self.bookings.create("ada@office.example", "Elm", "2026-10-11T09:00", "2026-10-11T09:15")
        self.assertEqual(caught.exception.left, 0)
        with self.assertRaises(OverAllowance):
            self.bookings.move(b, "2026-10-06T09:00", "2026-10-06T14:15", self.bookings.on("2026-10-06")[0])
        self.bookings.create("ada@office.example", "Elm", "2026-10-12T09:00", "2026-10-12T14:00")
        self.assertEqual(self.bookings.allowance("ada@office.example", "2026-10-12"), 300)


class AtOnce(unittest.TestCase):
    def test_one_member_in_two_processes_stays_within_the_allowance(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "rooms.db"
            connect(path).close()
            start, results = threading.Barrier(2, timeout=10), []

            def book(room):
                db = connect(path)
                start.wait()
                try:
                    results.append(Bookings(db).create("ada@office.example", room, "2026-10-05T08:00", "2026-10-05T14:00"))
                except OverAllowance:
                    results.append("over")
                db.close()

            threads = [threading.Thread(target=book, args=(room,), daemon=True) for room in ("Elm", "Oak")]
            for t in threads:
                t.start()
            for t in threads:
                t.join(20)
            self.assertCountEqual(results, [1, "over"])


if __name__ == "__main__":
    unittest.main()
