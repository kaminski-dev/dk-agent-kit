import fcntl
import logging
import smtplib

from rooms.db import write

log = logging.getLogger(__name__)


def enqueue(db, recipient, subject, text):
    """Leave a mail for the next `deliver`, inside the caller's transaction: it goes out if and only if that commits."""
    db.execute("INSERT INTO outbox (recipient, subject, text) VALUES (?, ?, ?)", (recipient, subject, text))


def deliver(db, mailer, lock_path):
    """Send what is waiting, oldest first. Returns how many mails went out."""
    sent = 0
    with open(lock_path, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:  # the run before this one is still sending, and two would send the same mail twice
            return 0
        for mail in db.execute("SELECT * FROM outbox WHERE status = 'pending' ORDER BY id").fetchall():
            try:
                mailer.send(mail["recipient"], mail["subject"], mail["text"])
                status = "sent"
                sent += 1
            except smtplib.SMTPRecipientsRefused:  # no such mailbox: trying again would not help
                status = "refused"
            except OSError as e:
                log.warning("mail %s stays queued: %s", mail["id"], e)
                continue
            with write(db):
                db.execute("UPDATE outbox SET status = ? WHERE id = ?", (status, mail["id"]))
    return sent
