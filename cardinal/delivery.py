import psycopg

from .jobs import enqueue
from .telegram import Telegram, TelegramRejected, TelegramUncertain


DELETE_DELAY = 60
POLL_LOCK = 670284143


def finish(connection, request_id, message_id=None, *, unknown=False, delay=DELETE_DELAY):
    with connection.transaction():
        row = connection.execute("""
            UPDATE telegram_deliveries SET state = %s, message_id = %s
            WHERE request_id = %s AND state IN ('sending', 'unknown')
            RETURNING telegram_id
        """, ("unknown" if unknown else "sent" if message_id is not None else "rejected",
              message_id, request_id)).fetchone()
        if not row:
            raise ValueError("The delivery is not awaiting a result.")
        if message_id is not None:
            enqueue(connection, f"delete-delivery:{request_id}", "timed", "delete_delivery",
                    {"chat_id": row[0], "message_id": message_id}, delay=delay)


def deliver(connection, api, request_id, user_id, episode_id, height):
    row = connection.execute("SELECT anime_id FROM episodes WHERE id=%s", (episode_id,)).fetchone()
    if not row:
        return "unavailable"
    anime_id = row[0]
    connection.execute("SELECT pg_advisory_lock_shared(-%s::bigint)", (anime_id,))
    try:
        if connection.execute("SELECT 1 FROM anime_deletions WHERE anime_id=%s", (anime_id,)).fetchone():
            return "unavailable"
        return _deliver(connection, api, request_id, user_id, episode_id, height)
    finally:
        connection.execute("SELECT pg_advisory_unlock_shared(-%s::bigint)", (anime_id,))


def _deliver(connection, api, request_id, user_id, episode_id, height):
    with connection.transaction():
        connection.execute("INSERT INTO users (telegram_id) VALUES (%s) ON CONFLICT DO NOTHING",
                           (user_id,))
        subscription = connection.execute("""
            SELECT coalesce(sub_expires_at > clock_timestamp(), false)
            FROM users WHERE telegram_id = %s FOR UPDATE
        """, (user_id,)).fetchone()[0]
        if connection.execute("SELECT 1 FROM telegram_deliveries WHERE request_id = %s",
                              (request_id,)).fetchone():
            return "duplicate"
        rendition = connection.execute("""
            SELECT r.archive_chat_id, r.archive_message_id, e.episode_num
            FROM renditions r JOIN episodes e ON e.id = r.episode_id
            WHERE e.published_at IS NOT NULL AND r.episode_id = %s AND r.height = %s
              AND r.archive_chat_id < 0 AND r.archive_message_id > 0
        """, (episode_id, height)).fetchone()
        if not rendition:
            return "unavailable"
        reserved = connection.execute("""
            INSERT INTO telegram_deliveries
                (request_id, telegram_id, episode_id, rendition_episode_id, height, is_trial, state)
            VALUES (%s, %s, %s, %s, %s, %s, 'sending')
            ON CONFLICT DO NOTHING RETURNING request_id
        """, (request_id, user_id, episode_id, episode_id, height, not subscription)).fetchone()
        if not reserved:
            return "no_trial"
    archive_chat, archive_message, episode_num = rendition
    try:
        result = api.call("copyMessage", chat_id=user_id, from_chat_id=archive_chat,
                          message_id=archive_message, protect_content=True,
                          caption=f"قسمت {episode_num} | {height}p\nاین پیام پس از ۶۰ ثانیه حذف می‌شود.")
        message_id = result.get("message_id") if isinstance(result, dict) else None
        if type(message_id) is not int or message_id <= 0:
            raise TelegramUncertain("Missing delivery message ID.")
    except TelegramRejected:
        finish(connection, request_id)
        return "rejected"
    except TelegramUncertain:
        finish(connection, request_id, unknown=True)
        return "unknown"
    finish(connection, request_id, message_id)
    return "sent"


def reconcile(settings, request_id, message_id):
    if message_id is not None and message_id <= 0:
        raise ValueError("The verified Telegram message ID must be positive.")
    with psycopg.connect(settings.database_url, autocommit=True) as connection:
        if not connection.execute("SELECT pg_try_advisory_lock(%s)", (POLL_LOCK,)).fetchone()[0]:
            raise ValueError("Stop the bot poller before reconciling a delivery.")
        finish(connection, request_id, message_id, delay=0)


def delete_delivery(payload, api=None):
    chat_id, message_id = payload["chat_id"], payload["message_id"]
    if chat_id <= 0 or message_id <= 0:
        raise ValueError("Only private delivery messages can be deleted.")
    api = api if api is not None else Telegram.from_env()
    try:
        if api.call("deleteMessage", chat_id=chat_id, message_id=message_id) is not True:
            raise TelegramUncertain("Bot API did not confirm deletion.")
    except TelegramRejected as error:
        if not error.message_missing:
            raise
