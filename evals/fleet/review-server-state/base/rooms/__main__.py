import argparse

from rooms.bookings import Bookings
from rooms.closing import close_room
from rooms.db import connect
from rooms.series import book_series


def main():
    p = argparse.ArgumentParser(prog="rooms")
    p.add_argument("--db", default="rooms.db")
    commands = p.add_subparsers(dest="command", required=True)
    day = commands.add_parser("day", help="the bookings of one day")
    day.add_argument("day")
    series = commands.add_parser("series", help="book the same time in several weeks")
    for name in ("member", "room", "starts_at", "ends_at"):
        series.add_argument(name)
    series.add_argument("weeks", type=int)
    closing = commands.add_parser("close", help="free a room that goes out of use")
    closing.add_argument("room")
    closing.add_argument("first_day")
    args = p.parse_args()
    db = connect(args.db)
    if args.command == "day":
        for b in Bookings(db).on(args.day):
            print(f"{b['starts_at'][11:]}-{b['ends_at'][11:]} {b['room']} {b['member']}")
    elif args.command == "series":
        print(*book_series(db, args.member, args.room, args.starts_at, args.ends_at, args.weeks))
    elif args.command == "close":
        print(*close_room(db, args.room, args.first_day), sep="\n")


if __name__ == "__main__":
    main()
