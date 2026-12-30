import json
import urllib.error
import urllib.parse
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

    def team(self, name):
        """Everyone in a team, as {"email", "name"}. The directory serves 50 a page and no count."""
        people, page = [], 1
        while True:
            try:
                people += self._get(f"/teams/{urllib.parse.quote(name)}/members?page={page}")
            except urllib.error.HTTPError as e:
                if e.code == 404 and page > 1:  # there is no page after the last one
                    return people
                raise
            page += 1
