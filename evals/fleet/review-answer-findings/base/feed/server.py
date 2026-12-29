import http.server
import json
import urllib.parse


class Handler(http.server.BaseHTTPRequestHandler):
    store = None  # set by serve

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
        if url.path != "/events":
            return self.answer(404, {"error": "not found"})
        before = urllib.parse.parse_qs(url.query).get("before", [None])[0]
        self.answer(200, self.store.page(before))


def serve(store, port):
    """An HTTP server on 127.0.0.1, not started yet; port 0 takes a free one."""
    handler = type("BoundHandler", (Handler,), {"store": store})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server
