import unittest

from feed.store import Store


class Page(unittest.TestCase):
    def test_newest_first(self):
        store = Store(":memory:")
        store.add("order", "2 x soup")
        store.add("order", "1 x bread")
        self.assertEqual([e["text"] for e in store.page()], ["1 x bread", "2 x soup"])


if __name__ == "__main__":
    unittest.main()
