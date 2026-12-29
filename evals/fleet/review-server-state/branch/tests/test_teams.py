import datetime
import io
import json
import unittest
import urllib.error
from unittest import mock

from rooms.bookings import Bookings
from rooms.db import connect
from rooms.directory import Directory
from rooms.teams import sync

NOW = datetime.datetime(2026, 10, 5, 8, 0)


def serve(pages, then=404):
    """The directory's answers for one team: its pages, then an error."""
    def urlopen(request, timeout):
        page = int(request.full_url.rpartition("=")[2])
        if page > len(pages):
            raise urllib.error.HTTPError(request.full_url, then, "", {}, None)
        return io.BytesIO(json.dumps([{"email": f"{n}@office.example", "name": n.title()} for n in pages[page - 1]]).encode())
    return mock.patch("urllib.request.urlopen", urlopen)


class Sync(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.directory = Directory("https://directory.example", "t")

    def active(self):
        return [r["name"] for r in self.db.execute("SELECT name FROM members WHERE active ORDER BY name")]

    def test_members_of_every_page_join(self):
        with serve([["ada", "bob"], ["cem"]]):
            self.assertEqual(sync(self.db, self.directory, "design", NOW), (3, 0))
        self.assertEqual(self.active(), ["Ada", "Bob", "Cem"])

    def test_a_directory_that_fails_halfway_changes_nothing(self):
        with serve([["ada", "bob"]]):
            sync(self.db, self.directory, "design", NOW)
        with serve([["ada"]], then=503), self.assertRaises(urllib.error.HTTPError):
            sync(self.db, self.directory, "design", NOW)
        self.assertEqual(self.active(), ["Ada", "Bob"])

    def test_whoever_left_loses_the_rooms_ahead(self):
        with serve([["ada", "bob"]]):
            sync(self.db, self.directory, "design", NOW)
        bookings = Bookings(self.db)
        bookings.create("bob@office.example", "Elm", "2026-10-02T09:00", "2026-10-02T10:00")
        bookings.create("bob@office.example", "Elm", "2026-10-06T09:00", "2026-10-06T10:00")
        bookings.create("ada@office.example", "Oak", "2026-10-06T09:00", "2026-10-06T10:00")
        with serve([["ada"]]):
            self.assertEqual(sync(self.db, self.directory, "design", NOW), (0, 1))
        self.assertEqual(self.active(), ["Ada"])
        self.assertEqual([r["room"] for r in bookings.on("2026-10-06")], ["Oak"])
        self.assertEqual(len(bookings.on("2026-10-02")), 1)


if __name__ == "__main__":
    unittest.main()
