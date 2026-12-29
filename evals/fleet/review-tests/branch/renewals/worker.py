import logging
import threading

log = logging.getLogger(__name__)


class Worker:
    """Runs a job again and again until stopped, `every` seconds apart. A job that raises is logged and runs again."""

    def __init__(self, job, every):
        self.job, self.every = job, every
        self._stopped = threading.Event()

    def run(self):
        while not self._stopped.is_set():
            try:
                self.job()
            except Exception:
                log.exception("the round failed")
            self._stopped.wait(self.every)

    def stop(self):
        self._stopped.set()
