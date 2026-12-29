"""Stock levels the webshop reports each hour."""


def handle_stock(payload, db):
    for line in payload["lines"]:
        db["stock"][line["sku"]] = max(0, int(line["count"]))
    return 200
