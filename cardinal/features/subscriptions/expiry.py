def expiry_sql(*, captured_clock=False):
    start = "granted_at" if captured_clock else "clock_timestamp()"
    return f"greatest(sub_expires_at, {start}) + make_interval(days => %s)"


def extend_subscription(db, telegram_id, days):
    return db.execute(f"""
        UPDATE users SET sub_expires_at={expiry_sql()}
        WHERE telegram_id=%s RETURNING sub_expires_at
    """, (days, telegram_id)).fetchone()[0]
