import re
from uuid import UUID, uuid4

import psycopg
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from itsdangerous import BadData, URLSafeTimedSerializer

from .admin import change, connect, permitted
from .features.subscriptions.grants import DURATION_ERROR, USER_NOT_FOUND, grant_dates, parse_grant_days, record_grant
from .features.subscriptions.providers import sales_integrations_configured
from .features.subscriptions.trx_chain import review_transfer
from .features.subscriptions.trx_orders import SalesNotReady, add_plan, sales_state

subscriptions = Blueprint("subscriptions", __name__, url_prefix="/subscriptions")
GRANT_CONFIRMATION_MAX_AGE = 15 * 60


def save_grant(confirmation_id, telegram_id, days):
    subject = f"{telegram_id}:grant:{confirmation_id}"
    return change("subscription_grant", subject,
                  lambda db: record_grant(db, confirmation_id, telegram_id, g.operator_id, days),
                  lambda error: str(error) if isinstance(error, ValueError) else DURATION_ERROR)


def grant_confirmation_signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="subscription-grant-confirmation")


def return_to_user(telegram_id):
    return redirect(url_for("subscriptions.lookup", telegram_id=telegram_id), code=303)


@subscriptions.post("/<int:telegram_id>/gift/preview")
@permitted("subscriptions")
def gift_preview(telegram_id):
    if not 0 < telegram_id < 2**63:
        abort(404)
    try:
        days = parse_grant_days(request.form.get("days", ""))
        with connect() as db:
            user = db.execute("SELECT username FROM users WHERE telegram_id=%s", (telegram_id,)).fetchone()
            if user is None:
                raise ValueError(USER_NOT_FOUND)
            _, expires_at = grant_dates(db, telegram_id, days)
    except (ValueError, psycopg.DataError) as error:
        flash(str(error) if isinstance(error, ValueError) else DURATION_ERROR)
        return return_to_user(telegram_id)
    confirmation = grant_confirmation_signer().dumps([uuid4().hex, telegram_id, g.operator_id, days])
    return render_template("subscription_grant_preview.html", telegram_id=telegram_id, username=user[0],
                           days=days, expires_at=expires_at, confirmation=confirmation)


@subscriptions.post("/<int:telegram_id>/gift")
@permitted("subscriptions")
def gift_confirm(telegram_id):
    if not 0 < telegram_id < 2**63:
        abort(404)
    try:
        key, target, operator, days = grant_confirmation_signer().loads(
            request.form.get("confirmation", ""), max_age=GRANT_CONFIRMATION_MAX_AGE)
        confirmation_id = UUID(hex=key)
        if target != telegram_id or operator != g.operator_id:
            raise ValueError()
    except (BadData, ValueError, TypeError):
        flash("تأیید هدیه معتبر نیست. دوباره پیش‌نمایش بگیرید.")
        return return_to_user(telegram_id)
    expires_at = save_grant(confirmation_id, telegram_id, days)
    if expires_at is not None:
        flash(f"اشتراک هدیه ثبت شد. تاریخ پایان ثبت‌شده: {expires_at.isoformat(sep=' ', timespec='seconds')}",
              "success")
    return return_to_user(telegram_id)


@subscriptions.get("/")
@permitted("subscriptions")
def lookup():
    query = request.args.get("telegram_id", "").strip()
    user, orders, gifts = None, [], []
    valid = bool(re.fullmatch("[0-9]{1,19}", query) and 0 < int(query) < 2**63)
    if valid:
        telegram_id = int(query)
        with connect() as db:
            user = db.execute("""
                SELECT u.telegram_id,u.username,u.sub_expires_at,u.sub_expires_at>now(),
                    (SELECT state FROM telegram_deliveries
                     WHERE telegram_id=u.telegram_id AND is_trial AND state<>'rejected')
                FROM users u WHERE u.telegram_id=%s
            """, (telegram_id,)).fetchone()
            if user:
                orders = db.execute("""
                    SELECT id,plan_name,amount_sun,state,created_at FROM trx_payment_orders
                    WHERE telegram_id=%s ORDER BY id DESC
                """, (telegram_id,)).fetchall()
                gifts = db.execute("""
                    SELECT o.username,g.days,g.granted_at,g.expires_at FROM subscription_grants g
                    JOIN admin_operators o ON o.id=g.operator_id
                    WHERE g.telegram_id=%s ORDER BY g.granted_at DESC,g.confirmation_id
                """, (telegram_id,)).fetchall()
    return render_template("subscriptions.html", query=query, valid=valid, user=user,
                           orders=orders, gifts=gifts)


@subscriptions.get("/sales")
@permitted("subscriptions")
def sales():
    with connect() as db:
        enabled = sales_state(db)
        plans = db.execute("""
            SELECT id,name,amount_sun,duration_days,enabled FROM trx_plans ORDER BY id
        """).fetchall()
    return render_template("admin_sales.html", enabled=enabled, plans=plans)


@subscriptions.post("/sales")
@permitted("subscriptions")
def toggle_sales():
    state = request.form.get("state")
    if state not in {"on", "off"}:
        abort(400)
    change(f"sales_{state}", "TRX", lambda db: sales_state(db, state, integrations_configured=sales_integrations_configured()),
           lambda error: "تنظیمات سرویس TRON یا کیف پول کامل نیست یا پایش زنجیره به‌روز نیست."
           if isinstance(error, SalesNotReady) else "وضعیت فروش تغییر نکرد.")
    return redirect(url_for("subscriptions.sales"), code=303)


@subscriptions.post("/plans")
@permitted("subscriptions")
def create_plan():
    def save(db):
        return add_plan(db, request.form.get("name", "").strip(),
                        int(request.form.get("amount", "")), int(request.form.get("days", "")))

    change("plan_create", None, save)
    return redirect(url_for("subscriptions.sales"), code=303)


@subscriptions.post("/plans/<int:plan_id>")
@permitted("subscriptions")
def toggle_plan(plan_id):
    state = request.form.get("state")
    if state not in {"on", "off"}:
        abort(400)

    def save(db):
        if not db.execute("UPDATE trx_plans SET enabled=%s WHERE id=%s",
                          (state == "on", plan_id)).rowcount:
            raise ValueError("Plan not found.")

    change(f"plan_{state}", plan_id, save)
    return redirect(url_for("subscriptions.sales"), code=303)


@subscriptions.get("/payments")
@permitted("subscriptions")
def payments():
    with connect() as db:
        transfers = db.execute("""
            SELECT t.tx_id,t.address,t.amount_sun,t.block_time,t.suggested_order_id,t.order_id,
                greatest(p.amount_sun - coalesce(f.received,0),0),
                p.state
            FROM trx_transfers t
            LEFT JOIN trx_payment_orders p ON p.id=t.order_id
            LEFT JOIN LATERAL (
                SELECT sum(amount_sun) AS received FROM trx_transfers
                WHERE order_id=t.order_id AND disposition<>'settled'
            ) f ON p.id IS NOT NULL
            WHERE t.disposition='review' ORDER BY t.block_height,t.tx_id
        """).fetchall()
    return render_template("admin_payments.html", transfers=transfers)


@subscriptions.post("/payments/<tx_id>")
@permitted("subscriptions")
def resolve_payment(tx_id):
    if not re.fullmatch("[0-9a-f]{64}", tx_id):
        abort(404)
    resolution = request.form.get("resolution")
    if resolution not in ("allocate", "settle"):
        abort(400)
    evidence = request.form.get("evidence", "").strip()
    order = request.form.get("order", "").strip()
    reference = request.form.get("reference", "").strip()

    def resolve(db):
        if not 1 <= len(evidence) <= 2000:
            raise ValueError("Evidence is required.")
        if resolution == "allocate":
            if reference or not re.fullmatch("[0-9]{1,19}", order) or not 0 < int(order) < 2**63:
                raise ValueError("An order ID is required.")
            review_transfer(db, tx_id, evidence, order_id=int(order))
        else:
            if order or not 1 <= len(reference) <= 250:
                raise ValueError("A settlement reference is required.")
            review_transfer(db, tx_id, evidence, settlement=reference)
        order_id = db.execute("""
            SELECT order_id FROM trx_review_log WHERE tx_id=%s ORDER BY id DESC LIMIT 1
        """, (tx_id,)).fetchone()[0]
        return f"{tx_id}:order:{order_id}" if order_id else tx_id

    change(f"payment_{resolution}", tx_id, resolve,
           "بررسی ثبت نشد. وضعیت تراکنش، مدرک، شناسهٔ سفارش یا مرجع تسویه را بررسی کنید.",
           use_result_subject=True)
    return redirect(url_for("subscriptions.payments"), code=303)
