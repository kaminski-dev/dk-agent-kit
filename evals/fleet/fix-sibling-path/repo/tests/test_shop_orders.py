import unittest

from intake.shop.orders import handle_order


class Orders(unittest.TestCase):
    def test_stores_an_order_in_cents(self):
        db = {"orders": []}
        self.assertEqual(handle_order({"number": "88001", "customer": "Bakker", "total": "12,50"}, db), 201)
        self.assertEqual(db["orders"][0]["cents"], 1250)

    def test_same_order_twice_is_stored_once(self):
        db = {"orders": []}
        for _ in range(2):
            handle_order({"number": "88001", "customer": "Bakker", "total": "9,95"}, db)
        self.assertEqual(len(db["orders"]), 1)


if __name__ == "__main__":
    unittest.main()
