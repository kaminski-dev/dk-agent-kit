import json
import urllib.request


class Directory:
    """The company directory's HTTP API."""

    def __init__(self, url, token):
        self.url, self.token = url, token

    def _get(self, path):
        request = urllib.request.Request(self.url + path, headers={"Authorization": f"Bearer {self.token}"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)

    def person(self, email):
        return self._get(f"/people/{email}")
