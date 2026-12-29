import datetime
import unittest

from renewals.pauses import NotPaused, pause, resume
from renewals.store import Store, Subscription


def day(month, number):
    return datetime.date(2026, month, number)


class Pausing(unittest.TestCase):
    def setUp(self):
        self.store = Store([Subscription("s1", "ada@mail.example", "Studio", day(11, 14))])

    def test_the_renewal_moves_by_the_days_paused(self):
        pause(self.store, "s1", day(11, 1))
        resume(self.store, "s1", day(11, 11))
        self.assertEqual(self.store.get("s1").renews_on, day(11, 24))

    def test_a_second_pause_keeps_the_first_day(self):
        pause(self.store, "s1", day(11, 1))
        pause(self.store, "s1", day(11, 5))
        self.assertEqual(self.store.get("s1").paused_on, day(11, 1))

    def test_a_running_subscription_cannot_be_resumed(self):
        with self.assertRaises(NotPaused):
            resume(self.store, "s1", day(11, 1))
            self.assertEqual(self.store.get("s1").renews_on, day(11, 14))


if __name__ == "__main__":
    unittest.main()
