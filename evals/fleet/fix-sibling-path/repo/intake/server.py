"""Routes a webhook path to its handler."""
import json

from intake.bank.payments import handle_payment
from intake.portal.deliveries import receive_delivery
from intake.portal.invoices import receive_invoice
from intake.shop.customers import handle_customer
from intake.shop.orders import handle_order
from intake.shop.refunds import handle_refund
from intake.shop.stock import handle_stock

ROUTES = {
    "/hooks/shop/order": handle_order,
    "/hooks/shop/customer": handle_customer,
    "/hooks/shop/stock": handle_stock,
    "/hooks/shop/refund": handle_refund,
    "/hooks/portal/delivery": receive_delivery,
    "/hooks/portal/invoice": receive_invoice,
    "/hooks/bank/payment": handle_payment,
}


def dispatch(path, body, db):
    handler = ROUTES.get(path)
    if handler is None:
        return 404
    return handler(json.loads(body), db)
