import json
import urllib.request


class Gateway:
    """The mail provider's API."""

    def __init__(self, url, key):
        self.url, self.key = url, key

    def send(self, to, subject, text):
        """Hand over one mail. Returns the provider's verdict: {"status": "queued", "id": …}, or {"status": "rejected",
        "reason": …} for an address it will not deliver to, which it answers with a 200 as well. Raises OSError when the
        provider cannot be reached or fails."""
        request = urllib.request.Request(self.url + "/messages", method="POST",
                                         data=json.dumps({"to": to, "subject": subject, "text": text}).encode(),
                                         headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
