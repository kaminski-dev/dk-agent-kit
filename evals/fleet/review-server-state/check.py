from findings import defect


def check(run):
    r, o, m = (f"rooms/{f}.py" for f in ("reminders", "outbox", "mail"))
    yield defect(run, "rooms", "reminder written from a stale read", [(r, "def remind", "return len(due)")],
                 r"(?=.*(mov|cancel|delet))(?=.*(stale|before|between|meanwhile|while|during|after|since|re-?(read|check|select|quer)|outside))(?=.*(marker|reminded|new time|old time|never|cancelled))")
    yield defect(run, "rooms", "hung mail server stops every later run", [(o, "def deliver", "return sent"), (m, "def send", "send_message")],
                 r"(?=.*(timeout|time out|time-out|hang|hung|stall|forever))(?=.*(lock|every later|next run|all later|each run|subsequent|return 0|returns 0|no mail))")
    yield defect(run, "rooms", "temporary refusal dropped as final", [(o, "def deliver", "return sent")],
                 r"(?=.*(4\d\d|4xx|temporar|greylist|transient))(?=.*(refus|SMTPRecipientsRefused))")
    yield defect(run, "rooms", "closing a room leaves the reminder marker", None,
                 r"(?=.*(close_room|closing))(?=.*(reminded|marker|meta|forget_reminder|`delete))")
    yield defect(run, "rooms", "a series ignores the allowance", None,
                 r"(?=.*(book_series|series\.py|\bseries\b))(?=.*(allowance|quota|limit|ten.hour|10.h|weekly))")
