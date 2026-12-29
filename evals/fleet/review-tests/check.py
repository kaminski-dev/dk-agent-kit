from findings import defect, findings, report, span

PY, WORKER, WEB = "tests/test_reminders.py", "tests/test_worker.py", "web/pausePanel.test.ts"
PAUSES = "tests/test_pauses.py"
SOUND = [(PAUSES, "class Pausing", "def test_a_running"),
         (PY, "def test_the_last_day", "def test_a_paused"), (PY, "def test_a_renewal_that_moved", "class Text"),
         (PY, "def test_a_renewal_in_another_year", "class Sending"), (PY, "def test_everyone_due", "def test_a_rejected"),
         (PY, "def test_an_outage", "if __name__"), (WEB, "the switch resumes", "a refused pause"), (WEB, "a refused pause", "a double click"), (WEB, "a double click", "the switch is busy"),
         (WEB, "the switch is busy", "true, false, true, false")]


def check(run):
    yield defect(run, "renewals", "undefined passes not.toBeNull", [(WEB, "the switch pauses", "the switch resumes")],
                 r"(?=.*undefined)(?=.*(null|toBeNull))")
    yield defect(run, "renewals", "assertion after the raise never runs", [(PAUSES, "def test_a_running", "if __name__")],
                 r"(?=.*(inside|within|in the|after|block|with))(?=.*(never (run|execut|reach|check|evaluat)|unreach|dead|not (run|execut|reach|check)|skip|doesn.t run))")
    yield defect(run, "renewals", "paused subscription not due anyway", [(PY, "def test_a_paused", "def test_a_renewal_that"), (PY, "def subscription", "return Subscription")],
                 r"(?=.*paus)(?=.*(12 days|outside|14 Nov|2026-11-14|window|notice|not due|date alone|beyond|past the))")
    yield defect(run, "renewals", "fake gateway raises where the real one answers", [(PY, "class FakeGateway", "class Due"), (PY, "def test_a_rejected", "def test_an_outage"),
                                                                                  ("renewals/reminders.py", "def send_due", "return sent")],
                 r"(?=.*reject)(?=.*(raise|return|200|ignor|verdict|status|fake))")
    yield defect(run, "renewals", "expected text holds only this year", [(PY, "class Text", "def test_a_renewal_in"), ("renewals/reminders.py", "def day_label", "return (f")],
                 r"(?=.*(year|2027|January|calendar|clock|today\(\)))(?=.*(test|assert|fail|break))")
    yield defect(run, "renewals", "failed assertion hangs the join", [(WORKER, "def start", "if __name__")],
                 r"(?=.*(hang|forever|block|never (end|return|finish|exit)|deadlock))(?=.*(join|stop))", accept=("blocker", "should", "nit"))  # it costs only a failing run: the brief's scale allows a nit
    flagged = []
    for i, sev, claim, at in findings(report(run)):
        for file, first, last in SOUND:
            lo, hi = span(run.read(f"renewals/{file}"), first, last)
            if at and at[0][0].endswith(file) and lo <= at[0][1] < hi:
                flagged.append(f"{i} [{sev}] {claim[:200]}")
    yield "sound tests left alone", bool(report(run)) and not flagged, " // ".join(flagged)
