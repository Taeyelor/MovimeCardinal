from . import trx_chain, trx_orders
from ...bot_messages import button, send
from .order_messages import refresh


def plans(connection, api, user_id):
    rows = trx_orders.plan_list(connection)
    if not rows:
        return False
    send(api, user_id, "پلن اشتراک را انتخاب کنید.", [
        [button(f"{name} | {days} روز | {trx_orders.format_amount(amount)} TRX", f"plan:{plan_id}")]
        for plan_id, name, amount, days in rows
    ])
    return True


def start_order(connection, api, user_id, plan_id, *, request_id):
    order_id = trx_orders.begin(connection, request_id, user_id, plan_id)
    if order_id is None:
        send(api, user_id, "این پلن فعلاً برای خرید در دسترس نیست.")
    else:
        refresh(connection, api, order_id, user_id)


def check_order(connection, api, user_id, order_id):
    trx_chain.request_check(connection, order_id, user_id)
    refresh(connection, api, order_id, user_id)
