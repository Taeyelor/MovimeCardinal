import hashlib
import json
import os
from datetime import timedelta, timezone
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

import psycopg
from psycopg.rows import dict_row

from .jobs import enqueue
from .telegram import NoRedirect, Telegram, TelegramRejected


BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def validate_address(address):
    if not isinstance(address, str) or len(address) != 34 or not address.startswith("T"):
        raise ValueError("Invalid TRON address.")
    number = 0
    for char in address:
        number = number * 58 + BASE58.index(char)
    raw = number.to_bytes(25, "big")
    if raw[0] != 65 or hashlib.sha256(hashlib.sha256(raw[:21]).digest()).digest()[:4] != raw[21:]:
        raise ValueError("Invalid TRON address.")
    return address


def format_amount(amount):
    whole, remainder = divmod(int(amount), 1_000_000)
    return f"{whole}.{remainder:06d}".rstrip("0").rstrip(".") if remainder else str(whole)


def add_plan(db, name, amount_sun, duration_days):
    return db.execute("""
        INSERT INTO trx_plans (name,amount_sun,duration_days) VALUES (%s,%s,%s) RETURNING id
    """, (name, amount_sun, duration_days)).fetchone()[0]


class SalesNotReady(ValueError):
    pass


def sales_state(db, state="status"):
    if state not in {"status", "on", "off"}:
        raise ValueError("Invalid sales state.")
    if state == "on":
        import os

        if not all(os.environ.get(key) for key in (
            "CARDINAL_TRX_CHAIN_URL", "CARDINAL_TRX_GENESIS_HASH", "CARDINAL_TRX_START_HEIGHT",
            "CARDINAL_TRX_WALLET_URL", "CARDINAL_TRX_WALLET_TOKEN"
        )):
            raise SalesNotReady("Configure the TRON provider and wallet service before enabling sales.")
        synced = db.execute("""
            SELECT block_time >= clock_timestamp() - interval '5 minutes' FROM trx_chain_cursor
        """).fetchone()
        if not synced or not synced[0]:
            raise SalesNotReady("Wait for the TRON scanner to catch up before enabling sales.")
    if state != "status":
        db.execute("UPDATE trx_sales SET enabled=%s", (state == "on",))
    return db.execute("SELECT enabled FROM trx_sales").fetchone()[0]


def plan_list(db):
    return db.execute("""
        SELECT id,name,amount_sun,duration_days FROM trx_plans
        WHERE enabled AND (SELECT enabled FROM trx_sales) ORDER BY id LIMIT 30
    """).fetchall()


def begin(db, request_id, user_id, plan_id, window=1800, cooldown=86400):
    with db.transaction():
        existing = db.execute("SELECT id FROM trx_payment_orders WHERE request_id=%s AND telegram_id=%s",
                              (request_id, user_id)).fetchone()
        if existing:
            return existing[0]
        if not db.execute("SELECT enabled FROM trx_sales FOR SHARE").fetchone()[0]:
            return None
        db.execute("INSERT INTO users (telegram_id) VALUES (%s) ON CONFLICT DO NOTHING", (user_id,))
        order = db.execute("""
            INSERT INTO trx_payment_orders
                (request_id,telegram_id,plan_id,plan_name,amount_sun,duration_days,window_seconds,cooldown_seconds)
            SELECT %s,%s,id,name,amount_sun,duration_days,%s,%s FROM trx_plans WHERE id=%s AND enabled
            ON CONFLICT (request_id) DO NOTHING RETURNING id
        """, (request_id, user_id, window, cooldown, plan_id)).fetchone()
        if not order:
            return None
        order_id = order[0]
        enqueue(db, f"trx-address:{order_id}", "timed", "trx_address", {"order_id": order_id})
        return order_id


def reserve(db, order_id, fresh=None):
    with db.transaction():
        order = db.execute("""
            SELECT state,window_seconds,cooldown_seconds FROM trx_payment_orders WHERE id=%s FOR UPDATE
        """, (order_id,)).fetchone()
        if not order or order[0] != "preparing":
            return True
        if fresh is not None:
            db.execute("INSERT INTO trx_addresses(address) VALUES (%s) ON CONFLICT DO NOTHING",
                       (validate_address(fresh),))
        candidate = db.execute("""
            SELECT address, EXISTS(SELECT 1 FROM trx_allocations a WHERE a.address=p.address) AS reused
            FROM trx_addresses p
            WHERE NOT EXISTS (SELECT 1 FROM trx_allocations a
                WHERE a.address=p.address AND a.released_at IS NULL)
            ORDER BY reused, created_at, address FOR UPDATE OF p SKIP LOCKED LIMIT 1
        """).fetchone()
        if not candidate:
            return False
        address, reused = candidate
        allocated = db.execute("SELECT clock_timestamp()").fetchone()[0]
        expires = allocated + timedelta(seconds=order[1])
        db.execute("""
            INSERT INTO trx_allocations (order_id,address,allocated_at,reused,release_after)
            VALUES (%s,%s,%s,%s,%s)
        """, (order_id, address, allocated, reused, expires + timedelta(seconds=order[2])))
        db.execute("UPDATE trx_payment_orders SET state='open',expires_at=%s WHERE id=%s",
                   (expires, order_id))
        enqueue(db, f"trx-expire:{order_id}", "timed", "trx_expire", {"order_id": order_id}, order[1])
        return True


def wallet_address(order_id):
    url = os.environ["CARDINAL_TRX_WALLET_URL"]
    parsed = urlsplit(url)
    if (not parsed.hostname or parsed.username or parsed.password or parsed.fragment or parsed.query
            or (parsed.scheme != "https" and not
                (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}))):
        raise ValueError("Wallet service requires HTTPS or loopback HTTP.")
    key = f"cardinal-order-{order_id}"
    request = Request(url, json.dumps({"reference": key}).encode(),
                      {"Content-Type": "application/json", "Idempotency-Key": key,
                       "Authorization": f"Bearer {os.environ['CARDINAL_TRX_WALLET_TOKEN']}"})
    with build_opener(NoRedirect()).open(request, timeout=10) as response:
        return validate_address(json.load(response)["address"])


def prepare(settings, order_id, wallet=wallet_address):
    with psycopg.connect(settings.database_url, autocommit=True) as db:
        if not reserve(db, order_id) and not reserve(db, order_id, wallet(order_id)):
            raise RuntimeError("No TRON address available.")
        refresh(db, Telegram.from_env(), order_id)


def details(db, order_id, user_id=None):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("""
            SELECT p.*,a.address,(SELECT coalesce(sum(t.amount_sun),0)
                FROM trx_transfers t WHERE t.order_id=p.id) AS verified_sun,
                EXISTS (SELECT 1 FROM trx_transfers t WHERE t.order_id=p.id
                    AND t.disposition='review') AS unsettled
            FROM trx_payment_orders p LEFT JOIN trx_allocations a ON a.order_id=p.id
            WHERE p.id=%s AND (%s::bigint IS NULL OR p.telegram_id=%s)
        """, (order_id, user_id, user_id)).fetchone()


def presentation(order):
    state = order["state"]
    order_id = order["id"]
    text = f'سفارش {order_id} | {order["plan_name"]}\nمبلغ: {format_amount(order["amount_sun"])} TRX'
    if state == "preparing":
        return text + "\nآدرس در حال آماده‌سازی است.", "به‌روزرسانی"
    if state == "paid":
        excess = order["verified_sun"] - order["amount_sun"]
        notice = f"\nمازاد برای بررسی: {format_amount(excess)} TRX" if excess > 0 and order["unsettled"] else ""
        return text + "\nپرداخت ثبت شد و اشتراک فعال است." + notice, "وضعیت"
    if state == "review":
        short = order["amount_sun"] - order["verified_sun"]
        notice = f"\nکسری تأییدشده: {format_amount(short)} TRX. برای روش تکمیل با پشتیبانی هماهنگ کنید." if 0 < short < order["amount_sun"] else ""
        return text + "\nسفارش در حال بررسی است. فعلاً واریز نکنید." + notice, "وضعیت"
    if state == "expired" or order.get("past_due"):
        return text + "\nمهلت گذشته است. به آدرس قبلی واریز نکنید.", "بررسی وضعیت"
    expires = order["expires_at"].astimezone(timezone.utc)
    return (text + f'\nشبکه: TRON (TRX)\nآدرس: {order["address"]}\nمهلت: {expires:%Y-%m-%d %H:%M} UTC',
            "پرداخت کردم")


def refresh(db, api, order_id, user_id=None):
    order = details(db, order_id, user_id)
    if not order:
        return
    if order["expires_at"] is not None:
        order["past_due"] = db.execute("SELECT clock_timestamp() >= %s", (order["expires_at"],)).fetchone()[0]
    text, label = presentation(order)
    payload = {"chat_id": order["telegram_id"], "text": text,
               "reply_markup": {"inline_keyboard": [[{"text": label, "callback_data": f"trx:{order_id}"}]]}}
    if order["message_id"] is not None:
        try:
            api.call("editMessageText", message_id=order["message_id"], **payload)
        except TelegramRejected as error:
            if not error.not_modified:
                raise
        return
    result = api.call("sendMessage", **payload)
    message_id = result.get("message_id") if isinstance(result, dict) else None
    if type(message_id) is not int or message_id <= 0:
        raise RuntimeError("Missing order message reference.")
    db.execute("UPDATE trx_payment_orders SET message_id=%s WHERE id=%s AND message_id IS NULL",
               (message_id, order_id))


def expire(settings, order_id, api=None):
    with psycopg.connect(settings.database_url, autocommit=True) as db:
        db.execute("""
            UPDATE trx_payment_orders SET state='expired'
            WHERE id=%s AND state='open' AND expires_at <= clock_timestamp()
        """, (order_id,))
        refresh(db, api if api is not None else Telegram.from_env(), order_id)
