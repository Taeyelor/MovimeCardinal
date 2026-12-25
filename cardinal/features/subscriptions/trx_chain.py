import hashlib
import logging
import re
import time
from datetime import datetime, timezone

import psycopg

from ...jobs import enqueue
from .expiry import extend_subscription
from .trx_orders import BASE58


LOG = logging.getLogger(__name__)
CHAIN_LOCK = 670284153
HASH = re.compile("[0-9a-f]{64}")
TIP_POLL_SECONDS = 30
CATCH_UP_BLOCKS = 120


def encode_address(hex_address):
    address = bytes.fromhex(hex_address)
    if len(address) != 21 or address[0] != 0x41:
        raise ValueError("Invalid TRON address.")
    checksum = hashlib.sha256(hashlib.sha256(address).digest()).digest()[:4]
    number = int.from_bytes(address + checksum, "big")
    encoded = ""
    while number:
        number, remainder = divmod(number, 58)
        encoded = BASE58[remainder] + encoded
    return encoded


def read_block(block):
    digest = block["blockID"]
    data = block["block_header"]["raw_data"]
    number = data.get("number", 0)
    stamp = data.get("timestamp", 0) if number == 0 else data["timestamp"]
    if (type(number) is not int or number < 0 or type(stamp) is not int or stamp < 0
            or not HASH.fullmatch(digest)):
        raise ValueError("Invalid TRON finalized block.")
    return number, digest, datetime.fromtimestamp(stamp / 1000, timezone.utc)


def native_transfers(block):
    for transaction in block.get("transactions", []):
        contracts = transaction["raw_data"]["contract"]
        if len(contracts) != 1 or contracts[0]["type"] != "TransferContract":
            continue
        values = contracts[0]["parameter"]["value"]
        result = transaction.get("ret", [])
        if len(result) != 1 or "contractRet" not in result[0]:
            raise ValueError("Finalized native transaction is missing its status.")
        if result[0]["contractRet"] != "SUCCESS":
            continue
        address = encode_address(values["to_address"])
        amount, tx_id = values["amount"], transaction["txID"]
        if type(amount) is not int or not 0 < amount < 2**63 or not HASH.fullmatch(tx_id):
            raise ValueError("Invalid native transaction.")
        yield (tx_id, address, amount)


def notified(db, order_id, key):
    enqueue(db, f"trx-notice:{order_id}:{key}", "timed", "trx_notice", {"order_id": order_id})


def activate(db, order_id):
    order = db.execute("""
        SELECT telegram_id,duration_days FROM trx_payment_orders WHERE id=%s FOR UPDATE
    """, (order_id,)).fetchone()
    if db.execute("SELECT 1 FROM trx_activations WHERE order_id=%s", (order_id,)).fetchone():
        return False
    expires = extend_subscription(db, order[0], order[1])
    db.execute("INSERT INTO trx_activations (order_id,expires_at) VALUES (%s,%s)", (order_id, expires))
    db.execute("UPDATE trx_payment_orders SET state='paid' WHERE id=%s", (order_id,))
    notified(db, order_id, "paid")
    return True


def record_transfer(db, block_height, when, tx_id, address, amount):
    if not db.execute("SELECT 1 FROM trx_addresses WHERE address=%s FOR UPDATE", (address,)).fetchone():
        return
    found = db.execute("""
        SELECT p.id,p.expires_at,p.amount_sun,p.state,a.reused FROM trx_allocations a
        JOIN trx_payment_orders p ON p.id=a.order_id WHERE a.address=%s AND a.allocated_at<=%s
        ORDER BY a.allocated_at DESC LIMIT 1 FOR UPDATE OF p
    """, (address, when)).fetchone()
    order_id = found[0] if found else None
    exact = bool(found and when < found[1] and amount == found[2]
                 and found[3] in {"open", "expired"} and not found[4])
    stored = db.execute("""
        INSERT INTO trx_transfers (tx_id,address,amount_sun,block_height,block_time,
                                   suggested_order_id,order_id,disposition)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING tx_id
    """, (tx_id, address, amount, block_height, when, order_id,
          order_id if exact else None, "credited" if exact else "review")).fetchone()
    if not stored:
        return
    if exact:
        activate(db, order_id)
    elif found and found[3] in {"open", "expired"}:
        db.execute("UPDATE trx_payment_orders SET state='review' WHERE id=%s", (order_id,))
        notified(db, order_id, "review")


def apply_block(db, block):
    number, digest, when = read_block(block)
    with db.transaction():
        previous = db.execute("SELECT block_height,block_hash,block_time FROM trx_chain_cursor FOR UPDATE").fetchone()
        if not previous or number != previous[0] + 1 or when < previous[2]:
            raise ValueError("TRON block is out of sequence.")
        if block["block_header"]["raw_data"]["parentHash"] != previous[1]:
            raise ValueError("TRON finalized block does not link to the saved cursor.")
        for tx_id, address, amount in native_transfers(block):
            record_transfer(db, number, when, tx_id, address, amount)
        db.execute("UPDATE trx_chain_cursor SET block_height=%s,block_hash=%s,block_time=%s", (number, digest, when))


def release_addresses(db):
    released = db.execute("""
        UPDATE trx_allocations a SET released_at=clock_timestamp()
        FROM trx_payment_orders p, trx_chain_cursor c
        WHERE a.order_id=p.id AND a.released_at IS NULL AND p.state IN ('expired','paid')
          AND clock_timestamp()>=a.release_after AND c.block_time>a.release_after
          AND NOT EXISTS (SELECT 1 FROM trx_transfers t WHERE t.address=a.address AND t.disposition='review')
        RETURNING a.address, a.order_id
    """).fetchall()
    for address, order_id in released:
        enqueue(db, f"wallet-sweep-order:{order_id}", "timed", "wallet_sweep", {"address": address})


def request_check(db, order_id, user_id):
    db.execute("""
        INSERT INTO trx_checks (order_id)
        SELECT id FROM trx_payment_orders WHERE id=%s AND telegram_id=%s
        ON CONFLICT (order_id) DO UPDATE SET requested_at=clock_timestamp()
    """, (order_id, user_id))


def review_transfer(db, tx_id, evidence, *, order_id=None, settlement=None):
    if not evidence.strip():
        raise ValueError("Payment review requires evidence and a reason.")
    with db.transaction():
        order = db.execute("""
            SELECT p.amount_sun,a.address FROM trx_payment_orders p JOIN trx_allocations a ON a.order_id=p.id
            WHERE p.id=%s FOR UPDATE OF p
        """, (order_id,)).fetchone() if order_id is not None else None
        transfer = db.execute("""
            SELECT address,order_id,disposition,suggested_order_id FROM trx_transfers
            WHERE tx_id=%s FOR UPDATE
        """, (tx_id,)).fetchone()
        if not transfer or transfer[2] != "review":
            raise ValueError("The transfer is not pending review.")
        if settlement:
            if transfer[1] is not None and not db.execute(
                "SELECT 1 FROM trx_activations WHERE order_id=%s", (transfer[1],)
            ).fetchone():
                raise ValueError("Complete the order before settling its allocated funds.")
            db.execute("UPDATE trx_transfers SET disposition='settled' WHERE tx_id=%s", (tx_id,))
            db.execute("""
                INSERT INTO trx_review_log (tx_id,order_id,action,evidence,settlement_reference)
                VALUES (%s,%s,'settled',%s,%s)
            """, (tx_id, transfer[1] or transfer[3], evidence, settlement))
            affected = transfer[1] or transfer[3]
            if affected:
                db.execute("""
                    UPDATE trx_payment_orders p SET state=CASE WHEN p.expires_at<=clock_timestamp()
                        THEN 'expired' ELSE 'open' END
                    WHERE p.id=%s AND p.state='review' AND NOT EXISTS (
                        SELECT 1 FROM trx_transfers t WHERE t.disposition='review'
                        AND (t.suggested_order_id=p.id OR t.order_id=p.id)
                    )
                """, (affected,))
                notified(db, affected, f"settled:{tx_id}")
            return
        if transfer[1] is not None or order_id is None:
            raise ValueError("The transfer already has a verified allocation or no order was given.")
        if not order or order[1] != transfer[0]:
            raise ValueError("The order does not match the transfer destination.")
        db.execute("UPDATE trx_transfers SET order_id=%s WHERE tx_id=%s", (order_id, tx_id))
        db.execute("""
            INSERT INTO trx_review_log(tx_id,order_id,action,evidence) VALUES (%s,%s,'allocated',%s)
        """, (tx_id, order_id, evidence))
        total = db.execute("SELECT sum(amount_sun) FROM trx_transfers WHERE order_id=%s",
                           (order_id,)).fetchone()[0]
        if total >= order[0]:
            activate(db, order_id)
            if total == order[0]:
                db.execute("""UPDATE trx_transfers SET disposition='credited'
                              WHERE order_id=%s AND disposition='review'""", (order_id,))
            else:
                notified(db, order_id, tx_id)
        else:
            db.execute("UPDATE trx_payment_orders SET state='review' WHERE id=%s", (order_id,))
            notified(db, order_id, tx_id)


def history_transfer(transaction, address):
    contracts = transaction.get("raw_data", {}).get("contract", [])
    if len(contracts) != 1 or contracts[0].get("type") != "TransferContract":
        return None
    result = transaction.get("ret") or []
    if len(result) != 1 or result[0].get("contractRet") != "SUCCESS":
        return None
    values = contracts[0].get("parameter", {}).get("value", {})
    target = values.get("to_address")
    if not isinstance(target, str) or encode_address(target) != address:
        return None
    amount, tx_id = values.get("amount"), transaction.get("txID")
    number, stamp = transaction.get("blockNumber"), transaction.get("block_timestamp")
    if (type(amount) is not int or not 0 < amount < 2**63 or not HASH.fullmatch(tx_id or "")
            or type(number) is not int or number < 0 or type(stamp) is not int or stamp < 0):
        raise ValueError("Invalid TRON account transaction.")
    return number, datetime.fromtimestamp(stamp / 1000, timezone.utc), tx_id, amount


def catch_up(db, chain, cursor_time, head):
    number, digest, when = head
    since = int(cursor_time.timestamp() * 1000)
    for (address,) in db.execute("SELECT address FROM trx_addresses ORDER BY address").fetchall():
        fingerprint = None
        for _ in range(100):
            page = chain.account_transactions(address, since, fingerprint)
            rows = page.get("data") if isinstance(page, dict) else None
            if not isinstance(rows, list):
                raise ValueError("TRON account history is unreadable.")
            for transaction in rows:
                transfer = history_transfer(transaction, address)
                if transfer is not None:
                    block_height, block_time, tx_id, amount = transfer
                    record_transfer(db, block_height, block_time, tx_id, address, amount)
            meta = page.get("meta") if isinstance(page.get("meta"), dict) else {}
            fingerprint = meta.get("fingerprint")
            if not fingerprint or not rows:
                break
    db.execute("UPDATE trx_chain_cursor SET block_height=%s,block_hash=%s,block_time=%s",
               (number, digest, when))


def scan(db, chain, start_height, batch_size=30, head=None):
    if not db.execute("SELECT pg_try_advisory_lock(%s)", (CHAIN_LOCK,)).fetchone()[0]:
        return
    try:
        cursor = db.execute("SELECT block_height, block_time FROM trx_chain_cursor").fetchone()
        if cursor is None:
            _, digest, when = read_block(chain.block(start_height))
            earliest = db.execute("SELECT min(allocated_at) FROM trx_allocations").fetchone()[0]
            if earliest is not None and when >= earliest:
                raise ValueError("Start height must precede the first allocation.")
            db.execute("INSERT INTO trx_chain_cursor (block_height,block_hash,block_time) VALUES (%s,%s,%s)",
                       (start_height, digest, when))
            cursor = (start_height, when)
        if head is None:
            head = chain.head()
        tip = head[0]
        if tip < cursor[0]:
            raise ValueError("TRON finalized node is behind the saved cursor.")
        cutoff = db.execute("SELECT clock_timestamp()").fetchone()[0]
        if tip - cursor[0] > CATCH_UP_BLOCKS:
            catch_up(db, chain, cursor[1], head)
            cursor = (tip, head[2])
        else:
            for number in range(cursor[0] + 1, min(tip, cursor[0] + batch_size) + 1):
                apply_block(db, chain.block(number))
        release_addresses(db)
        if tip - cursor[0] <= batch_size:
            db.execute("DELETE FROM trx_checks WHERE requested_at<=%s", (cutoff,))
    finally:
        db.execute("SELECT pg_advisory_unlock(%s)", (CHAIN_LOCK,))


def run(settings, stopped, chain, start_height):
    network_checked = False
    head = None
    head_at = 0.0
    while not stopped.is_set():
        interval = 3
        try:
            if not network_checked:
                chain.check_network()
                network_checked = True
            with psycopg.connect(settings.database_url, autocommit=True) as db:
                pending = db.execute("SELECT EXISTS(SELECT 1 FROM trx_checks)").fetchone()[0]
                now = time.monotonic()
                if head is None or pending or now - head_at >= TIP_POLL_SECONDS:
                    head = chain.head()
                    head_at = now
                scan(db, chain, start_height, head=head)
                interval = 1 if pending else 3
        except Exception as error:
            LOG.warning("TRON scan paused (%s); the cursor is retained.", type(error).__name__)
            head = None
            interval = 8
        stopped.wait(interval)
