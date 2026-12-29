class Post:
    """A Mailer that keeps what it is given, and raises failures[address] instead when there is one."""

    def __init__(self, failures=None):
        self.sent, self.failures = [], failures or {}

    def send(self, to, subject, text):
        if to in self.failures:
            raise self.failures[to]
        self.sent.append((to, subject, text))


class People:
    """A Directory whose people have the stand-ins given; anyone in unknown cannot be looked up."""

    def __init__(self, stand_ins=None, unknown=()):
        self.stand_ins, self.unknown = stand_ins or {}, unknown

    def person(self, email):
        if email in self.unknown:
            raise ConnectionRefusedError(email)
        return {"email": email, "stand_in": self.stand_ins.get(email)}


def queued(db):
    return [(r["recipient"], r["subject"]) for r in db.execute("SELECT * FROM outbox WHERE status = 'pending' ORDER BY id")]
