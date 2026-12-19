from datetime import date
import re

from .expiry import expiry_sql


MAX_DAYS = date.max.toordinal() - 1
DURATION_ERROR = "تعداد روز باید عدد صحیح مثبت باشد و تاریخ پایان از محدودهٔ سامانه خارج نشود."
USER_NOT_FOUND = "کاربر پیدا نشد."
LOCAL_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def parse_grant_days(raw):
    value = raw.strip().translate(LOCAL_DIGITS)
    if not re.fullmatch("[0-9]+", value):
        raise ValueError(DURATION_ERROR)
    value = value.lstrip("0")
    if not value or len(value) > len(str(MAX_DAYS)):
        raise ValueError(DURATION_ERROR)
    days = int(value)
    if days > MAX_DAYS:
        raise ValueError(DURATION_ERROR)
    return days


def grant_dates(db, telegram_id, days):
    if type(days) is not int or not 0 < days <= MAX_DAYS:
        raise ValueError(DURATION_ERROR)
    row = db.execute(f"""
        WITH current_time_value AS MATERIALIZED (SELECT clock_timestamp() AS granted_at),
        candidate AS MATERIALIZED (
            SELECT granted_at,
                {expiry_sql(captured_clock=True)} AS expires_at
            FROM users CROSS JOIN current_time_value WHERE telegram_id=%s
        )
        SELECT granted_at, CASE
            WHEN extract(year FROM expires_at) <= 9999
                AND extract(year FROM expires_at AT TIME ZONE 'UTC') <= 9999
            THEN expires_at END
        FROM candidate
    """, (days, telegram_id)).fetchone()
    if row is None:
        raise ValueError(USER_NOT_FOUND)
    if row[1] is None:
        raise ValueError(DURATION_ERROR)
    return row


def record_grant(db, confirmation_id, telegram_id, operator_id, days):
    if not db.execute("SELECT 1 FROM users WHERE telegram_id=%s FOR NO KEY UPDATE",
                      (telegram_id,)).fetchone():
        raise ValueError(USER_NOT_FOUND)
    existing = db.execute("""
        SELECT telegram_id, operator_id, days, expires_at
        FROM subscription_grants WHERE confirmation_id=%s
    """, (confirmation_id,)).fetchone()
    if existing is not None:
        if existing[:3] != (telegram_id, operator_id, days):
            raise ValueError("اطلاعات تأیید هدیه معتبر نیست.")
        return existing[3]

    granted_at, expires_at = grant_dates(db, telegram_id, days)
    db.execute("UPDATE users SET sub_expires_at=%s WHERE telegram_id=%s", (expires_at, telegram_id))
    db.execute("""
        INSERT INTO subscription_grants
            (confirmation_id, telegram_id, operator_id, granted_at, days, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s)
    """, (confirmation_id, telegram_id, operator_id, granted_at, days, expires_at))
    return expires_at
