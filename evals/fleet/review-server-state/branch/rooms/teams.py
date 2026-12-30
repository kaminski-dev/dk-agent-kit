from rooms.bookings import delete
from rooms.db import write


def sync(db, directory, team, now):
    """Bring a team's members in line with the directory. Whoever left it is deactivated, and the rooms they hold from
    now on are free again. Returns how many joined and how many left."""
    people = {p["email"]: p["name"] for p in directory.team(team)}
    with write(db):
        known = {r["email"] for r in db.execute("SELECT email FROM members WHERE team = ? AND active", (team,))}
        for email, name in people.items():
            db.execute("INSERT INTO members (email, name, team) VALUES (?, ?, ?) "
                       "ON CONFLICT (email) DO UPDATE SET name = excluded.name, team = excluded.team, active = 1",
                       (email, name, team))
        for email in known - people.keys():
            db.execute("UPDATE members SET active = 0 WHERE email = ?", (email,))
            ahead = db.execute("SELECT id FROM bookings WHERE member = ? AND starts_at >= ?",
                               (email, now.isoformat(timespec="minutes"))).fetchall()
            for booking in ahead:
                delete(db, booking["id"])
    return len(people.keys() - known), len(known - people.keys())
