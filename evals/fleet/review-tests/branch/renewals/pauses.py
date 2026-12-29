import datetime


class NotPaused(Exception):
    pass


def pause(store, id, today):
    """Stop the clock on a subscription. Pausing a paused one changes nothing."""
    s = store.get(id)
    if s.paused_on is None:
        s.paused_on = today
        store.save(s)
    return s


def resume(store, id, today):
    """Start the clock again: the renewal moves back by the days the pause took."""
    s = store.get(id)
    if s.paused_on is None:
        raise NotPaused(id)
    s.renews_on += datetime.timedelta(days=(today - s.paused_on).days)
    s.paused_on = None
    store.save(s)
    return s
