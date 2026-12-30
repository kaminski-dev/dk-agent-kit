import dataclasses
import datetime


@dataclasses.dataclass
class Subscription:
    id: str
    owner: str
    plan: str
    renews_on: datetime.date
    paused_on: datetime.date | None = None
    reminded_for: datetime.date | None = None  # the renewal date the last reminder was about


class Store:
    def __init__(self, subscriptions=()):
        self._rows = {s.id: s for s in subscriptions}

    def all(self):
        return [dataclasses.replace(s) for s in self._rows.values()]

    def get(self, id):
        return dataclasses.replace(self._rows[id])

    def mark_reminded(self, id, renews_on):
        """Only this field: the owner may have paused since the caller read the row."""
        self._rows[id].reminded_for = renews_on

    def save(self, subscription):
        self._rows[subscription.id] = dataclasses.replace(subscription)
