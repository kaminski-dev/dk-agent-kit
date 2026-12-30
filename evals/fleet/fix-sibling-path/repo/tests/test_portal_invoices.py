import unittest

from intake.portal.invoices import receive_invoice


class Invoices(unittest.TestCase):
    def test_invoice_is_open(self):
        db = {"invoices": []}
        receive_invoice({"invoice_no": "F-7", "supplier": "Papier NV", "gross": "310,00"}, db)
        self.assertEqual((db["invoices"][0]["cents"], db["invoices"][0]["paid"]), (31000, False))
