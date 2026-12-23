import psycopg

from ...bot_messages import button, send
from ...telegram import Telegram
from . import tickets


REPORT_PROMPT = "مشکل خود را در یک پیام بنویسید؛ تیم پشتیبانی بررسی و پاسخ می‌دهد."


def report_prompt(connection, api, user_id, episode_id=None):
    tickets.start_pending(connection, user_id, episode_id=episode_id)
    send(api, user_id, REPORT_PROMPT)


def reply_to_ticket(connection, api, user_id, ticket_id):
    row = connection.execute("""
        SELECT status FROM support_tickets WHERE id=%s AND telegram_id=%s
    """, (ticket_id, user_id)).fetchone()
    if row is None or row[0] == "closed":
        send(api, user_id, "این تیکت در دسترس نیست. برای گزارش تازه از /report استفاده کنید.")
        return
    tickets.start_pending(connection, user_id, ticket_id=ticket_id)
    send(api, user_id, f"پاسخ خود را برای تیکت #{ticket_id} بنویسید.")


def handle_text(connection, api, user_id, text):
    text = text.strip()
    if not text:
        return False
    pending = tickets.pending(connection, user_id)
    if pending:
        tickets.clear_pending(connection, user_id)
        if pending["ticket_id"]:
            if tickets.append_user_message(connection, pending["ticket_id"], text):
                send(api, user_id, f"پیام شما به تیکت #{pending['ticket_id']} افزوده شد.")
            else:
                send(api, user_id, "این تیکت بسته شده است. برای گزارش تازه از /report استفاده کنید.")
            return True
        ticket_id = tickets.create_ticket(connection, user_id, text, pending["episode_id"])
        send(api, user_id,
             f"پیام شما ثبت شد. تیم پشتیبانی به‌زودی پاسخ می‌دهد.\nشمارهٔ تیکت: #{ticket_id}")
        return True
    answered = tickets.answered_ticket(connection, user_id)
    if answered:
        tickets.append_user_message(connection, answered, text)
        send(api, user_id, f"پیام شما به تیکت #{answered} افزوده شد.")
        return True
    return False


def deliver_reply(settings, ticket_id, message_id):
    with psycopg.connect(settings.database_url) as db:
        row = db.execute("""
            SELECT t.telegram_id, m.body FROM support_messages m
            JOIN support_tickets t ON t.id=m.ticket_id
            WHERE m.id=%s AND m.ticket_id=%s
        """, (message_id, ticket_id)).fetchone()
    if not row:
        return
    telegram_id, body = row
    send(Telegram.from_env(), telegram_id, f"پاسخ پشتیبانی (تیکت #{ticket_id}):\n{body}",
         [[button("پاسخ به این تیکت", f"ticket:reply:{ticket_id}")]])
