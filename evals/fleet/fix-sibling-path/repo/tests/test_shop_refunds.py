import unittest

from intake.shop.refunds import handle_refund


class Refunds(unittest.TestCase):
    def test_refund_is_negative(self):
        db = {"credit_notes": []}
        handle_refund({"refund_id": "R1", "order": "88001", "amount": "9,95"}, db)
        self.assertEqual(db["credit_notes"][0]["cents"], -995)
