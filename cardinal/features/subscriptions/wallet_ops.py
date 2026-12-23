import json
import secrets
import time
from decimal import Decimal, InvalidOperation
from urllib.request import Request, build_opener

from psycopg.rows import dict_row

from ...jobs import enqueue
from ...telegram import NoRedirect
from . import wallet_settings
from .tron_keys import address_from_private_key
from .tron_wallet import TronWalletError
from .trx_orders import validate_address
from .wallet_crypto import decrypt, encrypt, wallet_secret


PRICE_URL = "https://api.coingecko.com/api/v3/simple/price?ids=tron&vs_currencies=usd"
PRICE_TTL = 300
PRICE_FAILURE_TTL = 60
_price_cache = {"at": 0.0, "value": None, "ttl": 0}


def parse_trx_amount(raw):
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


def create_child_address(db):
    private_key = secrets.token_hex(32)
    address = address_from_private_key(private_key)
    encrypted = encrypt(wallet_secret(), private_key)
    db.execute("INSERT INTO trx_addresses (address) VALUES (%s) ON CONFLICT DO NOTHING", (address,))
    db.execute("""
        INSERT INTO trx_wallets (address, role, key_encrypted) VALUES (%s, 'child', %s)
        ON CONFLICT (address) DO UPDATE SET key_encrypted=excluded.key_encrypted
    """, (address, encrypted))
    return address


def wallet_rows(db, limit, offset):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("""
            SELECT w.address, w.role, w.balance_sun, w.balance_checked_at,
                CASE
                    WHEN EXISTS (SELECT 1 FROM trx_allocations a
                                 WHERE a.address=w.address AND a.released_at IS NULL) THEN 'reserved'
                    WHEN EXISTS (SELECT 1 FROM trx_wallet_transfers t
                                 WHERE t.source_address=w.address AND t.status='sending') THEN 'sweeping'
                    ELSE 'free'
                END AS status,
                (SELECT max(t.created_at) FROM trx_wallet_transfers t
                 WHERE t.source_address=w.address OR t.destination_address=w.address) AS last_transfer
            FROM trx_wallets w
            ORDER BY (w.role='master') DESC, w.address
            LIMIT %s OFFSET %s
        """, (limit, offset)).fetchall()


def wallet_count(db):
    return db.execute("SELECT count(*) FROM trx_wallets").fetchone()[0]


def transfer_rows(db, limit, offset):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("""
            SELECT t.id, t.kind, t.source_address, t.destination_address, t.amount_sun,
                   t.status, t.tx_id, t.error, t.created_at, t.completed_at, o.username
            FROM trx_wallet_transfers t
            LEFT JOIN admin_operators o ON o.id=t.operator_id
            ORDER BY t.id DESC LIMIT %s OFFSET %s
        """, (limit, offset)).fetchall()


def transfer_count(db):
    return db.execute("SELECT count(*) FROM trx_wallet_transfers").fetchone()[0]


def refresh_balance(db, address, *, max_age=60):
    row = db.execute("""
        SELECT balance_sun, balance_checked_at, balance_checked_at > clock_timestamp() - %s * interval '1 second'
        FROM trx_wallets WHERE address=%s
    """, (max_age, address)).fetchone()
    if row is None:
        return None
    if row[2]:
        return row[0]
    try:
        config = wallet_settings.load(db)
        if not config.chain_configured:
            return row[0]
        balance = wallet_settings.wallet(config).balance(address)
    except (ValueError, TronWalletError):
        return row[0]
    db.execute("""
        UPDATE trx_wallets SET balance_sun=%s, balance_checked_at=clock_timestamp() WHERE address=%s
    """, (balance, address))
    return balance


def master_balance(db):
    row = db.execute("""
        SELECT master_address FROM trx_wallet_settings WHERE singleton
    """).fetchone()
    if not row or not row[0]:
        return 0
    return refresh_balance(db, row[0]) or 0


def usd_price():
    now = time.monotonic()
    if now - _price_cache["at"] < _price_cache["ttl"]:
        return _price_cache["value"]
    try:
        request = Request(PRICE_URL, headers={"Accept": "application/json"})
        with build_opener(NoRedirect()).open(request, timeout=5) as response:
            data = json.load(response)
        value = float(data["tron"]["usd"])
    except (OSError, ValueError, KeyError, TypeError):
        _price_cache.update(at=now, value=None, ttl=PRICE_FAILURE_TTL)
        return None
    _price_cache.update(at=now, value=value, ttl=PRICE_TTL)
    return value


def usd_value(sun):
    price = usd_price()
    if price is None:
        return None
    return price * (int(sun) / 1_000_000)


def _child_key(db, address):
    row = db.execute("SELECT key_encrypted FROM trx_wallets WHERE address=%s", (address,)).fetchone()
    if not row or not row[0]:
        raise ValueError("Child wallet key is missing.")
    return decrypt(wallet_secret(), row[0])


def _reserved(db, address):
    return db.execute("""
        SELECT 1 FROM trx_allocations WHERE address=%s AND released_at IS NULL
    """, (address,)).fetchone() is not None


def sweep_address(db, address):
    config = wallet_settings.load(db, with_key=True)
    if not config.configured or not config.auto_sweep:
        return "skipped"
    if _reserved(db, address):
        return "reserved"
    balance = refresh_balance(db, address, max_age=0)
    if balance is None:
        return "missing"
    amount = balance - config.fee_reserve_sun
    if amount <= 0 or amount < config.sweep_threshold_sun:
        return "insufficient"
    dedupe = f"sweep:{address}:{balance}"
    transfer_id = db.execute("""
        INSERT INTO trx_wallet_transfers
            (kind, source_address, destination_address, amount_sun, status, dedupe_key)
        VALUES ('sweep', %s, %s, %s, 'sending', %s)
        ON CONFLICT (dedupe_key) DO NOTHING RETURNING id
    """, (address, config.master_address, amount, dedupe)).fetchone()
    if transfer_id is None:
        return "duplicate"
    transfer_id = transfer_id[0]
    try:
        tx_id = wallet_settings.wallet(config).transfer(
            _child_key(db, address), config.master_address, amount)
    except (ValueError, TronWalletError) as error:
        db.execute("""
            UPDATE trx_wallet_transfers SET status='failed', error=%s, completed_at=clock_timestamp()
            WHERE id=%s
        """, (str(error)[:500], transfer_id))
        return "failed"
    db.execute("""
        UPDATE trx_wallet_transfers SET status='sent', tx_id=%s, completed_at=clock_timestamp()
        WHERE id=%s
    """, (tx_id, transfer_id))
    db.execute("UPDATE trx_wallets SET balance_sun=%s, balance_checked_at=clock_timestamp() WHERE address=%s",
               (config.fee_reserve_sun, address))
    return "sent"


def manual_transfer(db, operator_id, destination, amount_sun):
    validate_address(destination)
    if type(amount_sun) is not int or amount_sun <= 0:
        raise ValueError("مبلغ انتقال باید عدد صحیح مثبت باشد.")
    config = wallet_settings.load(db, with_key=True)
    if not config.configured:
        raise ValueError("تنظیمات کیف پول کامل نیست.")
    transfer_id = db.execute("""
        INSERT INTO trx_wallet_transfers
            (kind, source_address, destination_address, amount_sun, status, operator_id)
        VALUES ('manual', %s, %s, %s, 'sending', %s) RETURNING id
    """, (config.master_address, destination, amount_sun, operator_id)).fetchone()[0]
    try:
        tx_id = wallet_settings.wallet(config).transfer(config.master_key, destination, amount_sun)
    except (ValueError, TronWalletError) as error:
        db.execute("""
            UPDATE trx_wallet_transfers SET status='failed', error=%s, completed_at=clock_timestamp()
            WHERE id=%s
        """, (str(error)[:500], transfer_id))
        raise ValueError(f"انتقال انجام نشد: {error}") from error
    db.execute("""
        UPDATE trx_wallet_transfers SET status='sent', tx_id=%s, completed_at=clock_timestamp()
        WHERE id=%s
    """, (tx_id, transfer_id))
    return transfer_id, tx_id


def periodic_sweep(db):
    config = wallet_settings.load(db)
    if not config.configured or not config.auto_sweep:
        return
    candidates = db.execute("""
        SELECT w.address FROM trx_wallets w
        WHERE w.role='child' AND w.balance_sun > %s
          AND NOT EXISTS (SELECT 1 FROM trx_allocations a
                          WHERE a.address=w.address AND a.released_at IS NULL)
          AND NOT EXISTS (SELECT 1 FROM trx_wallet_transfers t
                          WHERE t.source_address=w.address AND t.status='sending')
          AND NOT EXISTS (SELECT 1 FROM jobs j
                          WHERE j.kind='wallet_sweep' AND j.status IN ('pending','running')
                            AND j.payload->>'address'=w.address)
    """, (config.fee_reserve_sun + config.sweep_threshold_sun,)).fetchall()
    for (address,) in candidates:
        enqueue(db, f"wallet-sweep:{address}:{time.time_ns()}", "timed", "wallet_sweep",
                {"address": address})
