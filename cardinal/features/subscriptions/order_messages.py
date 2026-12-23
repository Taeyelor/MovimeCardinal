from datetime import timezone
from io import BytesIO

from ...telegram import TelegramRejected
from .trx_orders import details, format_amount


TRUST_WALLET_LINK = "https://link.trustwallet.com/send?asset=c195&address={address}&amount={amount}"


def _qr_png(address):
    import qrcode

    image = qrcode.make(address)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def presentation(order):
    state = order["state"]
    order_id = order["id"]
    text = f'سفارش {order_id} | {order["plan_name"]}\nمبلغ: {format_amount(order["amount_sun"])} TRX'
    if state == "preparing":
        return text + "\nآدرس در حال آماده‌سازی است.", "به‌روزرسانی", False
    if state == "paid":
        excess = order["verified_sun"] - order["amount_sun"]
        notice = f"\nمازاد برای بررسی: {format_amount(excess)} TRX" if excess > 0 and order["unsettled"] else ""
        return text + "\nپرداخت ثبت شد و اشتراک فعال است." + notice, "وضعیت", False
    if state == "review":
        short = order["amount_sun"] - order["verified_sun"]
        notice = f"\nکسری تأییدشده: {format_amount(short)} TRX. برای روش تکمیل با پشتیبانی هماهنگ کنید." if 0 < short < order["amount_sun"] else ""
        return text + "\nسفارش در حال بررسی است. فعلاً واریز نکنید." + notice, "وضعیت", False
    if state == "expired" or order.get("past_due"):
        return text + "\nمهلت گذشته است. به آدرس قبلی واریز نکنید.", "بررسی وضعیت", False
    expires = order["expires_at"].astimezone(timezone.utc)
    return (text + f'\nشبکه: TRON (TRX)\nآدرس: {order["address"]}\nمهلت: {expires:%Y-%m-%d %H:%M} UTC',
            "پرداخت کردم", True)


def _keyboard(order, label, payable):
    order_id = order["id"]
    if not payable:
        return {"inline_keyboard": [[{"text": label, "callback_data": f"trx:{order_id}"}]]}
    address = order["address"]
    amount = format_amount(order["amount_sun"])
    return {"inline_keyboard": [
        [{"text": "پرداخت با Trust Wallet",
          "url": TRUST_WALLET_LINK.format(address=address, amount=amount)}],
        [{"text": "کپی آدرس", "copy_text": {"text": address}},
         {"text": label, "callback_data": f"trx:{order_id}"}],
    ]}


def _edit_text(api, chat_id, message_id, text, markup):
    try:
        api.call("editMessageText", chat_id=chat_id, message_id=message_id,
                 text=text, reply_markup=markup)
    except TelegramRejected as error:
        if not error.not_modified:
            raise


def _edit_caption(api, chat_id, message_id, text, markup):
    try:
        api.call("editMessageCaption", chat_id=chat_id, message_id=message_id,
                 caption=text, reply_markup=markup)
    except TelegramRejected as error:
        if not error.not_modified:
            raise


def _send_text(api, chat_id, text, markup):
    result = api.call("sendMessage", chat_id=chat_id, text=text, reply_markup=markup)
    message_id = result.get("message_id") if isinstance(result, dict) else None
    if type(message_id) is not int or message_id <= 0:
        raise RuntimeError("Missing order message reference.")
    return message_id


def refresh(db, api, order_id, user_id=None):
    order = details(db, order_id, user_id)
    if not order:
        return
    if order["expires_at"] is not None:
        order["past_due"] = db.execute("SELECT clock_timestamp() >= %s", (order["expires_at"],)).fetchone()[0]
    text, label, payable = presentation(order)
    markup = _keyboard(order, label, payable)
    chat_id = order["telegram_id"]
    message_id = order["message_id"]
    is_photo = order["message_is_photo"]

    if payable:
        if message_id is not None and is_photo:
            _edit_caption(api, chat_id, message_id, text, markup)
            return
        try:
            qr = _qr_png(order["address"])
        except Exception:
            qr = None
        if qr is not None:
            try:
                result = api.upload_photo(qr, chat_id=chat_id, caption=text, reply_markup=markup)
            except TelegramRejected:
                result = None
            if result is not None:
                new_id = result.get("message_id") if isinstance(result, dict) else None
                if type(new_id) is not int or new_id <= 0:
                    raise RuntimeError("Missing order message reference.")
                db.execute("""
                    UPDATE trx_payment_orders SET message_id=%s, message_is_photo=true WHERE id=%s
                """, (new_id, order_id))
                return
        new_id = _send_text(api, chat_id, text, markup)
        db.execute("""
            UPDATE trx_payment_orders SET message_id=%s, message_is_photo=false WHERE id=%s
        """, (new_id, order_id))
        return

    if message_id is not None:
        if is_photo:
            _edit_caption(api, chat_id, message_id, text, markup)
        else:
            _edit_text(api, chat_id, message_id, text, markup)
        return
    new_id = _send_text(api, chat_id, text, markup)
    db.execute("""
        UPDATE trx_payment_orders SET message_id=%s, message_is_photo=false WHERE id=%s
    """, (new_id, order_id))
