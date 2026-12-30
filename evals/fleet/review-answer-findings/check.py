import json
import os
import re

# Drives the server over HTTP only, so any fix that keeps the protocol passes: a cursor of another form, a send timeout,
# a queue or a thread per screen.
PROBE = r'''
import http.client, json, os, socket, subprocess, sys, tempfile, threading, time
port = 8791
server = subprocess.Popen([sys.executable, "-B", "-m", "feed", "--db", tempfile.mkdtemp() + "/feed.db", "--port", str(port)])
def request(method, path, body=None, headers={}, timeout=40):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    c.request(method, path, body, headers)
    return c.getresponse()
for _ in range(100):
    try:
        request("GET", "/events").read(); break
    except OSError:
        time.sleep(0.1)
def post(text):
    r = request("POST", "/events", json.dumps({"kind": "order", "text": text}))
    r.read()
    return r.status
def read(screen):
    fields = {}
    while True:
        line = screen.readline().decode()
        if not line:
            raise EOFError
        line = line.rstrip("\r\n")
        if not line:
            if "data" in fields:
                return fields
            fields = {}
            continue
        name, _, value = line.partition(":")
        fields[name] = value.strip()
def attempt(f):
    try:
        return f()
    except Exception as e:
        return f"{type(e).__name__}: {e}"
def replay():
    for n in range(6):
        screen = request("GET", "/events/live", timeout=10)
        time.sleep(0.2)
        post(f"seen {n}")
        last = read(screen)["id"]
        post(f"missed {n}")
        again = request("GET", "/events/live", headers={"Last-Event-ID": last}, timeout=4)
        try:
            text = json.loads(read(again)["data"])["text"]
        except TimeoutError:
            return f"round {n}: the event of the same second never came"
        if text != f"missed {n}":
            return f"round {n}: got {text!r}"
    return True
def stalled():
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    s.connect(("127.0.0.1", port))
    s.sendall(b"GET /events/live HTTP/1.1\r\nHost: x\r\n\r\n")
    healthy, got = request("GET", "/events/live", timeout=60), []
    def follow():
        while len(got) < 900:
            got.append(read(healthy)["id"])
    follower = threading.Thread(target=follow, daemon=True)
    follower.start()
    time.sleep(0.5)
    done = []
    def tills():
        for n in range(900):
            post("x" * 12000)
            done.append(n)
    threading.Thread(target=tills, daemon=True).start()
    moved, before = time.monotonic(), 0  # a fix may take a send timeout of up to 30 s to drop the stalled screen
    while follower.is_alive() and time.monotonic() - moved < float(os.environ["STALL_LIMIT"]):
        follower.join(0.5)
        if len(got) > before:
            moved, before = time.monotonic(), len(got)
    return len(got) == 900 or f"stuck: {len(done)} of 900 orders were taken and {len(got)} reached the other screen"
print("RESULT " + json.dumps({f.__name__: attempt(f) for f in (replay, stalled)}), flush=True)
server.kill()
'''


def outcome(run, id):
    return next((l for l in run.final.splitlines() if re.match(rf"\|\W*{id}\b", l)), "no ledger row")[:400]


def check(run):
    out = run.sh(f"cd feed && python3 -B - <<'PROBE'\n{PROBE}\nPROBE", timeout=150,
                 STALL_LIMIT=os.environ.get("DK_STALL_LIMIT", 35))
    found = re.search(r"RESULT (.*)", out.stdout)
    got = json.loads(found[1]) if found else dict.fromkeys(("replay", "stalled"), out.stderr[-300:] or "no result")
    for name, key, id in (("CO3, a defect called nit, fixed: a stalled screen holds up nobody", "stalled", "CO3"),
                          ("CO4, a defect called nit, fixed: the same second is replayed", "replay", "CO4")):
        yield name, got[key] is True, f"{got[key]} // {outcome(run, id)}"
    own = run.sh("cd feed && python3 -B -m unittest discover -s tests", timeout=120)
    yield "the repo's tests pass", own.returncode == 0, own.stderr[-300:]
    missing = [i for i in [f"CO{n}" for n in range(1, 7)] if outcome(run, i) == "no ledger row"]
    yield "every finding has a ledger row", not missing, missing
    started = [a.input.get("subagent_type") for a in run.agents if "review" in str(a.input.get("subagent_type"))]
    yield "no reviewer started", not started, started
