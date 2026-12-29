import logging
import queue
import threading
import unittest

from renewals.worker import Worker


class Rounds(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.rounds = queue.Queue()

    def start(self, worker):
        thread = threading.Thread(target=worker.run)
        thread.start()
        self.addCleanup(thread.join)
        return thread

    def test_a_round_that_fails_is_followed_by_the_next(self):
        def job():
            self.rounds.put("round")
            raise RuntimeError("first")

        worker = Worker(job, every=0.01)
        self.start(worker)
        self.assertEqual([self.rounds.get(timeout=5) for _ in range(3)], ["round"] * 3)
        worker.stop()

    def test_stop_ends_the_wait_between_rounds(self):
        worker = Worker(lambda: self.rounds.put("round"), every=3600)
        thread = self.start(worker)
        self.rounds.get(timeout=5)
        worker.stop()
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(self.rounds.empty())


if __name__ == "__main__":
    unittest.main()
