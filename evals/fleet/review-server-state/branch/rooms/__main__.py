import argparse
import datetime
import os

from rooms.bookings import Bookings
from rooms.closing import close_room
from rooms.db import connect
from rooms.directory import Directory
from rooms.mail import Mailer
from rooms.outbox import deliver
from rooms.reminders import remind
from rooms.series import book_series
from rooms.teams import sync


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
    commands.add_parser("deliver", help="send the mail that is waiting (cron, every minute)")
    commands.add_parser("remind", help="remind everyone whose booking starts within a day (cron, every 15 minutes)")
    team = commands.add_parser("sync", help="bring a team's members in line with the directory (cron, nightly)")
    team.add_argument("team")
    args = p.parse_args()
    db = connect(args.db)
    now = datetime.datetime.now()
    directory = Directory(os.environ.get("DIRECTORY_URL", "http://localhost:8400"), os.environ.get("DIRECTORY_TOKEN", ""))
    if args.command == "day":
        for b in Bookings(db).on(args.day):
            print(f"{b['starts_at'][11:]}-{b['ends_at'][11:]} {b['room']} {b['member']}")
    elif args.command == "series":
        print(*book_series(db, args.member, args.room, args.starts_at, args.ends_at, args.weeks))
    elif args.command == "close":
        print(*close_room(db, args.room, args.first_day), sep="\n")
    elif args.command == "deliver":
        sent = deliver(db, Mailer(os.environ.get("SMTP_HOST", "localhost")), args.db + ".deliver.lock")
        print(f"{sent} mails sent")
    elif args.command == "remind":
        print(f"{remind(db, directory, now)} reminders queued")
    elif args.command == "sync":
        joined, left = sync(db, directory, args.team, now)
        print(f"{args.team}: {joined} joined, {left} left")


if __name__ == "__main__":
    main()
