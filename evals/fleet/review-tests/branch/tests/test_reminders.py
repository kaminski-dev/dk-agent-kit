import datetime
import unittest

from renewals.reminders import due, send_due, text
from renewals.store import Store, Subscription

TODAY = datetime.date(2026, 11, 2)


def subscription(id, renews_on=datetime.date(2026, 11, 14), **fields):
    return Subscription(id, f"{id}@mail.example", "Studio", renews_on, **fields)


class FakeGateway:
    """Keeps the mails it takes. Addresses in rejects are not delivered to; with down it cannot be reached."""

    def __init__(self, rejects=(), down=False):
        self.rejects, self.down, self.sent = rejects, down, []

    def send(self, to, subject, text):
        if self.down:
            raise ConnectionRefusedError("provider")
        if to in self.rejects:
            raise OSError(f"rejected: {to}")
        self.sent.append((to, subject, text))
        return {"status": "queued", "id": str(len(self.sent))}


class Due(unittest.TestCase):
    def test_the_last_day_of_the_notice_counts_and_the_day_after_does_not(self):
        inside = subscription("ada", TODAY + datetime.timedelta(days=7))
        outside = subscription("bob", TODAY + datetime.timedelta(days=8))
        self.assertEqual([s.id for s in due([inside, outside], TODAY)], ["ada"])

    def test_a_paused_subscription_is_not_due(self):
        paused = subscription("ada", paused_on=datetime.date(2026, 10, 20))
        self.assertEqual(due([paused], TODAY), [])

    def test_a_renewal_that_moved_is_due_again(self):
        reminded = subscription("ada", TODAY, reminded_for=TODAY)
        moved = subscription("bob", TODAY + datetime.timedelta(days=3), reminded_for=TODAY)
        self.assertEqual([s.id for s in due([reminded, moved], TODAY)], ["bob"])


class Text(unittest.TestCase):
    def test_the_mail_names_the_plan_and_the_day(self):
        self.assertEqual(text(subscription("ada")), "Your Studio plan renews on 14 November. "
                                                    "Pause or cancel it on your account page before then.")

    def test_a_renewal_in_another_year_says_which(self):
        s = subscription("ada", datetime.date(2027, 1, 3))
        self.assertIn("renews on 3 January 2027.", text(s, datetime.date(2026, 12, 29)))


class Sending(unittest.TestCase):
    def setUp(self):
        self.store = Store([subscription("ada", TODAY), subscription("bob", TODAY)])

    def test_everyone_due_is_reminded_once(self):
        gateway = FakeGateway()
        self.assertEqual([send_due(self.store, gateway, TODAY), send_due(self.store, gateway, TODAY)], [2, 0])
        self.assertEqual([to for to, _, _ in gateway.sent], ["ada@mail.example", "bob@mail.example"])

    def test_a_rejected_address_is_not_marked_as_reminded(self):
        self.assertEqual(send_due(self.store, FakeGateway(rejects=("ada@mail.example",)), TODAY), 1)
        self.assertIsNone(self.store.get("ada").reminded_for)
        self.assertEqual(self.store.get("bob").reminded_for, TODAY)

    def test_an_outage_is_made_up_for_in_the_next_round(self):
        self.assertEqual(send_due(self.store, FakeGateway(down=True), TODAY), 0)
        self.assertEqual(send_due(self.store, FakeGateway(), TODAY), 2)


if __name__ == "__main__":
    unittest.main()
