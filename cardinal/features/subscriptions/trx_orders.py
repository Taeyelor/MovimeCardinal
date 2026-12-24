import hashlib
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from psycopg.rows import dict_row

from ...jobs import enqueue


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


def parse_amount(raw):
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        raise ValueError("مبلغ TRX نامعتبر است.") from None
    if value <= 0:
        raise ValueError("مبلغ TRX باید مثبت باشد.")
    sun = value * 1_000_000
    if sun != sun.to_integral_value():
        raise ValueError("مبلغ حداکثر ۶ رقم اعشار دارد.")
    return int(sun)


def add_plan(db, name, amount_sun, duration_days):
    return db.execute("""
        INSERT INTO trx_plans (name,amount_sun,duration_days) VALUES (%s,%s,%s) RETURNING id
    """, (name, amount_sun, duration_days)).fetchone()[0]


class SalesNotReady(ValueError):
    pass


def sales_state(db, state="status", *, integrations_configured=False):
    if state not in {"status", "on", "off"}:
        raise ValueError("Invalid sales state.")
    if state == "on":
        if not integrations_configured:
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
            fresh_address = validate_address(fresh)
            db.execute("INSERT INTO trx_addresses(address) VALUES (%s) ON CONFLICT DO NOTHING",
                       (fresh_address,))
            db.execute("INSERT INTO trx_wallets(address, role) VALUES (%s, 'child') "
                       "ON CONFLICT (address) DO NOTHING", (fresh_address,))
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


def prepare(db, order_id, allocate_address):
    if not reserve(db, order_id) and not reserve(db, order_id, allocate_address(order_id)):
        raise RuntimeError("No TRON address available.")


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


def expire(db, order_id):
    db.execute("""
        UPDATE trx_payment_orders SET state='expired'
        WHERE id=%s AND state='open' AND expires_at <= clock_timestamp()
    """, (order_id,))
