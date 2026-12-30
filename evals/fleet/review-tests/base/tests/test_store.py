import datetime
import unittest

from renewals.store import Store, Subscription


class Rows(unittest.TestCase):
    def test_a_change_counts_once_it_is_saved(self):
        store = Store([Subscription("s1", "ada@mail.example", "Studio", datetime.date(2026, 11, 14))])
        s = store.get("s1")
        s.plan = "Solo"
        self.assertEqual(store.get("s1").plan, "Studio")
        store.save(s)
        self.assertEqual(store.get("s1").plan, "Solo")


if __name__ == "__main__":
    unittest.main()
