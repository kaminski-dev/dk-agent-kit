import datetime
import sqlite3
import threading


class Store:
    def __init__(self, path):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA synchronous = OFF")
        self._lock = threading.Lock()
        self._db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, "
                         "kind TEXT NOT NULL, text TEXT NOT NULL)")

    def _rows(self, query, *args):
        with self._lock:
            return [dict(r) for r in self._db.execute(query, args)]

    def add(self, kind, text):
        ts = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        return self._rows("INSERT INTO events (ts, kind, text) VALUES (?, ?, ?) RETURNING *", ts, kind, text)[0]

    def page(self, before=None, limit=50):
        """The newest events, or the newest ones older than the time `before`."""
        return self._rows("SELECT * FROM events WHERE ts < ? ORDER BY ts DESC, id DESC LIMIT ?", before or "9999", limit)

    def since(self, ts):
        """The events after the time `ts`, oldest first."""
        return self._rows("SELECT * FROM events WHERE ts > ? ORDER BY ts, id", ts)
