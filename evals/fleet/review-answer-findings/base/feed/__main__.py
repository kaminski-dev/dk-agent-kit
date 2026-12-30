import argparse

from feed.server import serve
from feed.store import Store

p = argparse.ArgumentParser(prog="feed")
p.add_argument("--db", default="feed.db")
p.add_argument("--port", type=int, default=8700)
args = p.parse_args()
serve(Store(args.db), args.port).serve_forever()
