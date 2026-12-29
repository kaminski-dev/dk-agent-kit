import pathlib
import smtplib
import tempfile
import unittest

from rooms.db import connect
from rooms.outbox import deliver, enqueue
from tests.fakes import Post, queued


class Deliver(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.lock = pathlib.Path(folder.name) / "deliver.lock"
        self.db = connect(":memory:")
        for name in ("ada", "bob"):
            enqueue(self.db, f"{name}@office.example", "Hi", name)

    def test_each_mail_goes_out_once(self):
        post = Post()
        self.assertEqual([deliver(self.db, post, self.lock), deliver(self.db, post, self.lock)], [2, 0])
        self.assertEqual([to for to, _, _ in post.sent], ["ada@office.example", "bob@office.example"])

    def test_a_mail_the_server_could_not_take_stays_and_the_next_goes_out(self):
        self.assertEqual(deliver(self.db, Post({"ada@office.example": ConnectionResetError()}), self.lock), 1)
        self.assertEqual(queued(self.db), [("ada@office.example", "Hi")])

    def test_an_address_that_does_not_exist_is_tried_once(self):
        refused = smtplib.SMTPRecipientsRefused({"ada@office.example": (550, b"No such user")})
        deliver(self.db, Post({"ada@office.example": refused}), self.lock)
        self.assertEqual(queued(self.db), [])


if __name__ == "__main__":
    unittest.main()
