import http.server
import json
import urllib.parse

from feed.hub import Hub


class Handler(http.server.BaseHTTPRequestHandler):
    store = None  # set by serve, as is hub
    hub = None

    def log_message(self, *args):
        pass

    def answer(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/events/live":
            return self.live()
        if url.path != "/events":
            return self.answer(404, {"error": "not found"})
        before = urllib.parse.parse_qs(url.query).get("before", [None])[0]
        self.answer(200, self.store.page(before))

    def live(self):
        """A stream of server-sent events. A screen that reconnects sends the id of the last event it got."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.close_connection = True
        self.hub.subscribe(self.connection, self.headers.get("Last-Event-ID"))
        try:
            while self.connection.recv(1024):  # a screen sends nothing more; this ends when it hangs up
                pass
        except OSError:
            pass
        self.hub.unsubscribe(self.connection)

    def do_POST(self):
        if self.path != "/events":
            return self.answer(404, {"error": "not found"})
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.answer(201, self.hub.publish(body["kind"], body["text"]))


def serve(store, port):
    """An HTTP server on 127.0.0.1, not started yet; port 0 takes a free one."""
    handler = type("BoundHandler", (Handler,), {"store": store, "hub": Hub(store)})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server
