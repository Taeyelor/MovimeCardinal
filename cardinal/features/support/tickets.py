from psycopg.rows import dict_row

from ...jobs import enqueue


PENDING_TTL = 600


def ensure_user(db, telegram_id):
    db.execute("INSERT INTO users (telegram_id) VALUES (%s) ON CONFLICT DO NOTHING", (telegram_id,))


def start_pending(db, telegram_id, *, episode_id=None, ticket_id=None, ttl=PENDING_TTL):
    db.execute("""
        INSERT INTO support_pending (telegram_id, episode_id, ticket_id, requested_at, expires_at)
        VALUES (%s, %s, %s, clock_timestamp(), clock_timestamp() + %s * interval '1 second')
        ON CONFLICT (telegram_id) DO UPDATE SET
            episode_id=excluded.episode_id, ticket_id=excluded.ticket_id,
            requested_at=excluded.requested_at, expires_at=excluded.expires_at
    """, (telegram_id, episode_id, ticket_id, ttl))


def pending(db, telegram_id):
    row = db.execute("""
        SELECT episode_id, ticket_id, expires_at > clock_timestamp() FROM support_pending
        WHERE telegram_id=%s
    """, (telegram_id,)).fetchone()
    if row is None:
        return None
    if not row[2]:
        clear_pending(db, telegram_id)
        return None
    return {"episode_id": row[0], "ticket_id": row[1]}


def clear_pending(db, telegram_id):
    db.execute("DELETE FROM support_pending WHERE telegram_id=%s", (telegram_id,))


def create_ticket(db, telegram_id, body, episode_id=None):
    body = body.strip()
    if not body:
        raise ValueError("متن گزارش خالی است.")
    ensure_user(db, telegram_id)
    with db.transaction():
        ticket_id = db.execute("""
            INSERT INTO support_tickets (telegram_id, episode_id) VALUES (%s, %s) RETURNING id
        """, (telegram_id, episode_id)).fetchone()[0]
        db.execute("""
            INSERT INTO support_messages (ticket_id, author, body) VALUES (%s, 'user', %s)
        """, (ticket_id, body[:4000]))
    return ticket_id


def append_user_message(db, ticket_id, body):
    body = body.strip()
    if not body:
        return False
    with db.transaction():
        row = db.execute("""
            SELECT status FROM support_tickets WHERE id=%s FOR UPDATE
        """, (ticket_id,)).fetchone()
        if row is None or row[0] == "closed":
            return False
        db.execute("""
            INSERT INTO support_messages (ticket_id, author, body) VALUES (%s, 'user', %s)
        """, (ticket_id, body[:4000]))
        db.execute("""
            UPDATE support_tickets SET status='open', updated_at=clock_timestamp() WHERE id=%s
        """, (ticket_id,))
    return True


def answered_ticket(db, telegram_id):
    row = db.execute("""
        SELECT id FROM support_tickets WHERE telegram_id=%s AND status='answered'
        ORDER BY updated_at DESC, id DESC LIMIT 1
    """, (telegram_id,)).fetchone()
    return row[0] if row else None


def operator_reply(db, ticket_id, operator_id, body):
    body = body.strip()
    if not body:
        raise ValueError("متن پاسخ خالی است.")
    with db.transaction():
        row = db.execute("""
            SELECT telegram_id, status FROM support_tickets WHERE id=%s FOR UPDATE
        """, (ticket_id,)).fetchone()
        if row is None:
            raise ValueError("تیکت پیدا نشد.")
        if row[1] == "closed":
            raise ValueError("این تیکت بسته شده است.")
        message_id = db.execute("""
            INSERT INTO support_messages (ticket_id, author, operator_id, body)
            VALUES (%s, 'operator', %s, %s) RETURNING id
        """, (ticket_id, operator_id, body[:4000])).fetchone()[0]
        db.execute("""
            UPDATE support_tickets SET status='answered', updated_at=clock_timestamp() WHERE id=%s
        """, (ticket_id,))
        enqueue(db, f"support-reply:{message_id}", "timed", "support_reply",
                {"ticket_id": ticket_id, "message_id": message_id})
    return message_id


def close_ticket(db, ticket_id, operator_id):
    with db.transaction():
        row = db.execute("""
            SELECT status FROM support_tickets WHERE id=%s FOR UPDATE
        """, (ticket_id,)).fetchone()
        if row is None:
            raise ValueError("تیکت پیدا نشد.")
        if row[0] == "closed":
            return False
        db.execute("""
            UPDATE support_tickets SET status='closed', closed_at=clock_timestamp(),
                updated_at=clock_timestamp() WHERE id=%s
        """, (ticket_id,))
        db.execute("""
            INSERT INTO support_messages (ticket_id, author, operator_id, body)
            VALUES (%s, 'system', %s, 'تیکت توسط اپراتور بسته شد.')
        """, (ticket_id, operator_id))
    return True


def list_tickets(db, status, limit, offset):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("""
            SELECT t.id, t.telegram_id, u.username, t.status, t.episode_id,
                   t.created_at, t.updated_at, t.closed_at,
                   (SELECT body FROM support_messages m WHERE m.ticket_id=t.id
                    ORDER BY m.id DESC LIMIT 1) AS last_body,
                   (SELECT count(*) FROM support_messages m WHERE m.ticket_id=t.id) AS messages
            FROM support_tickets t LEFT JOIN users u ON u.telegram_id=t.telegram_id
            WHERE (%s::text IS NULL OR t.status=%s)
            ORDER BY t.updated_at DESC, t.id DESC
            LIMIT %s OFFSET %s
        """, (status, status, limit, offset)).fetchall()


def ticket_count(db, status):
    return db.execute("""
        SELECT count(*) FROM support_tickets WHERE (%s::text IS NULL OR status=%s)
    """, (status, status)).fetchone()[0]


def ticket_detail(db, ticket_id):
    with db.cursor(row_factory=dict_row) as cursor:
        ticket = cursor.execute("""
            SELECT t.*, u.username FROM support_tickets t
            LEFT JOIN users u ON u.telegram_id=t.telegram_id WHERE t.id=%s
        """, (ticket_id,)).fetchone()
        if ticket is None:
            return None, []
        messages = cursor.execute("""
            SELECT m.id, m.author, m.body, m.created_at, o.username AS operator
            FROM support_messages m LEFT JOIN admin_operators o ON o.id=m.operator_id
            WHERE m.ticket_id=%s ORDER BY m.id
        """, (ticket_id,)).fetchall()
    return ticket, messages


def user_tickets(db, telegram_id, limit=20, offset=0):
    return db.execute("""
        SELECT id, status, created_at, updated_at FROM support_tickets
        WHERE telegram_id=%s ORDER BY updated_at DESC, id DESC LIMIT %s OFFSET %s
    """, (telegram_id, limit, offset)).fetchall()


def user_ticket_count(db, telegram_id):
    return db.execute("SELECT count(*) FROM support_tickets WHERE telegram_id=%s",
                      (telegram_id,)).fetchone()[0]
