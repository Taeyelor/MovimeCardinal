from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from itsdangerous import BadData, URLSafeTimedSerializer

from .admin import change, connect, permitted
from .features.subscriptions import wallet_ops, wallet_settings
from .features.subscriptions.trx_orders import format_amount
from .pagination import page_url, paginate, parse_page


wallets = Blueprint("wallets", __name__, url_prefix="/wallets")
TRANSFER_CONFIRMATION_MAX_AGE = 15 * 60


def transfer_signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="wallet-transfer-confirmation")


@wallets.get("/")
@permitted("subscriptions")
def listing():
    page = parse_page(request.args.get("page"))
    transfer_page = parse_page(request.args.get("tpage"))
    with connect() as db:
        total = wallet_ops.wallet_count(db)
        pagination = paginate(total, page)
        rows = wallet_ops.wallet_rows(db, pagination["page_size"], pagination["offset"])
        for row in rows:
            balance = wallet_ops.refresh_balance(db, row["address"])
            if balance is not None:
                row["balance_sun"] = balance
        transfer_total = wallet_ops.transfer_count(db)
        transfers_pagination = paginate(transfer_total, transfer_page)
        transfers = wallet_ops.transfer_rows(db, transfers_pagination["page_size"],
                                              transfers_pagination["offset"])
        config = wallet_settings.load(db)
    return render_template("admin_wallets.html", wallets=rows, pagination=pagination,
                           transfers=transfers, transfers_pagination=transfers_pagination,
                           configured=config.configured, config=config,
                           page_url=page_url("wallets.listing"))


@wallets.route("/settings", methods=("GET", "POST"))
@permitted("subscriptions")
def settings():
    with connect() as db:
        config = wallet_settings.load(db)
    if request.method == "POST":
        result = change("wallet_settings", "wallet", lambda db: wallet_settings.save(db, request.form),
                        lambda error: str(error) if isinstance(error, ValueError) else "تنظیمات کیف پول ذخیره نشد.")
        if result is not None:
            flash("تنظیمات کیف پول ذخیره شد.", "success")
            return redirect(url_for("wallets.settings"), code=303)
        with connect() as db:
            config = wallet_settings.load(db)
    return render_template("admin_wallet_settings.html", config=config,
                           has_key=bool(config.master_address and config.chain_url))


@wallets.route("/transfer", methods=("GET", "POST"))
@permitted("subscriptions")
def transfer():
    if request.method == "POST":
        action = request.form.get("action", "")
        if action == "preview":
            destination = request.form.get("destination", "").strip()
            try:
                amount_sun = wallet_ops.parse_trx_amount(request.form.get("amount", ""))
                from .features.subscriptions.trx_orders import validate_address

                validate_address(destination)
            except ValueError as error:
                flash(str(error))
                return render_template("admin_wallet_transfer.html",
                                       destination=destination,
                                       amount=request.form.get("amount", "")), 422
            token = transfer_signer().dumps([destination, amount_sun, g.operator_id])
            return render_template("admin_wallet_transfer.html", destination=destination,
                                   amount_sun=amount_sun, amount=format_amount(amount_sun),
                                   confirmation=token, preview=True)
        if action == "confirm":
            try:
                destination, amount_sun, operator = transfer_signer().loads(
                    request.form.get("confirmation", ""), max_age=TRANSFER_CONFIRMATION_MAX_AGE)
                if operator != g.operator_id:
                    raise ValueError()
            except (BadData, ValueError, TypeError):
                flash("تأیید انتقال معتبر نیست. دوباره پیش‌نمایش بگیرید.")
                return redirect(url_for("wallets.transfer"), code=303)
            result = change("wallet_transfer", destination,
                            lambda db: wallet_ops.manual_transfer(db, g.operator_id, destination, amount_sun),
                            lambda error: str(error) if isinstance(error, ValueError) else "انتقال انجام نشد.",
                            use_result_subject=True)
            if result is not None:
                flash(f"انتقال انجام شد. شناسهٔ تراکنش: {result[1]}", "success")
            return redirect(url_for("wallets.transfer"), code=303)
        abort(400)
    return render_template("admin_wallet_transfer.html")
