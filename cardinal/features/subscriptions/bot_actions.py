from zoneinfo import ZoneInfo

from . import trx_chain, trx_orders
from ...bot_messages import button, send
from .order_messages import refresh


TEHRAN = ZoneInfo("Asia/Tehran")


def selling(connection):
    return bool(trx_orders.plan_list(connection))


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


def status(connection, api, user_id):
    row = connection.execute("""
        SELECT sub_expires_at, sub_expires_at > clock_timestamp()
        FROM users WHERE telegram_id = %s
    """, (user_id,)).fetchone()
    if row and row[1]:
        send(api, user_id, f"اشتراک فعال است تا {row[0].astimezone(TEHRAN):%Y-%m-%d}.")
        return
    trial_used = connection.execute("""
        SELECT 1 FROM telegram_deliveries
        WHERE telegram_id = %s AND is_trial AND state <> 'rejected' LIMIT 1
    """, (user_id,)).fetchone() is not None
    text = ("اشتراک فعالی ندارید؛ سهمیهٔ آزمایشی مصرف شده است." if trial_used
            else "اشتراک فعالی ندارید؛ یک قسمت آزمایشی رایگان دارید.")
    rows = [[button("پلن‌ها", "plans")]] if trx_orders.plan_list(connection) else None
    send(api, user_id, text, rows)
