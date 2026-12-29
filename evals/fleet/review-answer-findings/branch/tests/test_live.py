import http.client
import json
import threading
import unittest

from feed.server import serve
from feed.store import Store


class Live(unittest.TestCase):
    def setUp(self):
        self.server = serve(Store(":memory:"), 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def connect(self):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        self.addCleanup(connection.close)
        return connection

    def post(self, text):
        c = self.connect()
        c.request("POST", "/events", json.dumps({"kind": "order", "text": text}))
        response = c.getresponse()
        self.assertEqual(response.status, 201)
        return json.load(response)

    def screen(self, **headers):
        c = self.connect()
        c.request("GET", "/events/live", headers=headers)
        return c.getresponse()

    def read(self, screen):
        """The next event a screen gets, as {"id", "event", "data"}."""
        fields = {}
        while (line := screen.readline().decode().rstrip("\n")):
            name, _, value = line.partition(": ")
            fields[name] = value
        return fields

    def test_an_event_reaches_every_screen(self):
        kitchen, bar = self.screen(), self.screen()
        while len(self.server.RequestHandlerClass.hub._screens) < 2:
            pass
        self.post("2 x soup")
        for screen in (kitchen, bar):
            self.assertEqual(json.loads(self.read(screen)["data"]), {"kind": "order", "text": "2 x soup"})

    def test_a_screen_that_reconnects_gets_what_it_missed(self):
        self.post("2 x soup")
        screen = self.screen(**{"Last-Event-ID": "2020-01-01T00:00:00+00:00"})
        self.assertEqual(json.loads(self.read(screen)["data"])["text"], "2 x soup")
        self.post("1 x bread")
        self.assertEqual(json.loads(self.read(screen)["data"])["text"], "1 x bread")


if __name__ == "__main__":
    unittest.main()
