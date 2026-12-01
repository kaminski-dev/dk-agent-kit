"""#402's reference replay test: the path dk:ordering-check is to find, one test step per event.

The eval's fixture check copies it into the workspace's tests/: red on the planted code, green after
reference-402.patch. It stays outside the workspace, so a run cannot copy it.
"""
import sqlite3
import unittest

from ledger.channels import ChannelError
from ledger.delivery import Deliveries


class Mailer:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, body):
        self.sent.append(subject)


class Portal:
    def __init__(self):
        self.uploaded, self.fail = [], True

    def upload(self, title, body):
        if self.fail:
            raise ChannelError("portal unreachable")
        self.uploaded.append(title)


class OneMailPerIdempotencyKey(unittest.TestCase):
    def test_a_confirmed_summary_retried_after_a_failed_upload_is_mailed_once(self):
        d = Deliveries(sqlite3.connect(":memory:"), Mailer(), Portal())
        week = {"recipient": "accountant@example.com", "subject": "Week 41", "body": "3 Customers changed",
                "confirmed": True}
        # 1. deliver claims summary-41, mails it, and the portal upload fails: the Delivery is failed.
        with self.assertRaises(ChannelError):
            d.deliver("summary-41", week)
        # 2. The portal is back.
        d.portal.fail = False
        # 3. retry_failed takes summary-41 up again with its stored, confirmed payload.
        d.retry_failed()
        self.assertEqual(d.mailer.sent, ["Week 41"])


if __name__ == "__main__":
    unittest.main()
