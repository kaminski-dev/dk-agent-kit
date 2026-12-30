from rooms.db import write


def close_room(db, room, first_day):
    """Free a room that goes out of use: its bookings from first_day on are gone. Returns who had one."""
    with write(db):
        gone = db.execute("SELECT DISTINCT member FROM bookings WHERE room = ? AND starts_at >= ? ORDER BY member",
                          (room, first_day)).fetchall()
        db.execute("DELETE FROM bookings WHERE room = ? AND starts_at >= ?", (room, first_day))
    return [r["member"] for r in gone]
