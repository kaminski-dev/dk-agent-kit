import json
import threading


def frame(event):
    """One event as text/event-stream has it."""
    data = json.dumps({"kind": event["kind"], "text": event["text"]})
    return f"id: {event['ts']}\nevent: {event['kind']}\ndata: {data}\n\n".encode()


class Hub:
    """Passes each new event on to every screen that is connected."""

    def __init__(self, store):
        self.store = store
        self._lock = threading.Lock()
        self._screens = set()

    def publish(self, kind, text):
        """Store an event and send it to the screens. The lock keeps the order the same for all of them."""
        with self._lock:
            event = self.store.add(kind, text)
            for screen in list(self._screens):
                try:
                    screen.sendall(frame(event))
                except OSError:
                    self._screens.discard(screen)
        return event

    def subscribe(self, screen, last_seen=None):
        """Send the screen what it missed since last_seen, then every event from here on."""
        with self._lock:
            try:
                for event in self.store.since(last_seen) if last_seen else []:
                    screen.sendall(frame(event))
            except OSError:
                return
            self._screens.add(screen)

    def unsubscribe(self, screen):
        with self._lock:
            self._screens.discard(screen)
