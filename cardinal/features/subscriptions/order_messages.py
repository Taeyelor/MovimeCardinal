from datetime import timezone

from ...telegram import TelegramRejected
from .trx_orders import details, format_amount


def presentation(order):
    state = order["state"]
    order_id = order["id"]
    text = f'سفارش {order_id} | {order["plan_name"]}\nمبلغ: {format_amount(order["amount_sun"])} TRX'
    if state == "preparing":
        return text + "\nآدرس در حال آماده‌سازی است.", "به‌روزرسانی"
    if state == "paid":
        excess = order["verified_sun"] - order["amount_sun"]
        notice = f"\nمازاد برای بررسی: {format_amount(excess)} TRX" if excess > 0 and order["unsettled"] else ""
        return text + "\nپرداخت ثبت شد و اشتراک فعال است." + notice, "وضعیت"
    if state == "review":
        short = order["amount_sun"] - order["verified_sun"]
        notice = f"\nکسری تأییدشده: {format_amount(short)} TRX. برای روش تکمیل با پشتیبانی هماهنگ کنید." if 0 < short < order["amount_sun"] else ""
        return text + "\nسفارش در حال بررسی است. فعلاً واریز نکنید." + notice, "وضعیت"
    if state == "expired" or order.get("past_due"):
        return text + "\nمهلت گذشته است. به آدرس قبلی واریز نکنید.", "بررسی وضعیت"
    expires = order["expires_at"].astimezone(timezone.utc)
    return (text + f'\nشبکه: TRON (TRX)\nآدرس: {order["address"]}\nمهلت: {expires:%Y-%m-%d %H:%M} UTC',
            "پرداخت کردم")


def refresh(db, api, order_id, user_id=None):
    order = details(db, order_id, user_id)
    if not order:
        return
    if order["expires_at"] is not None:
        order["past_due"] = db.execute("SELECT clock_timestamp() >= %s", (order["expires_at"],)).fetchone()[0]
    text, label = presentation(order)
    payload = {"chat_id": order["telegram_id"], "text": text,
               "reply_markup": {"inline_keyboard": [[{"text": label, "callback_data": f"trx:{order_id}"}]]}}
    if order["message_id"] is not None:
        try:
            api.call("editMessageText", message_id=order["message_id"], **payload)
        except TelegramRejected as error:
            if not error.not_modified:
                raise
        return
    result = api.call("sendMessage", **payload)
    message_id = result.get("message_id") if isinstance(result, dict) else None
    if type(message_id) is not int or message_id <= 0:
        raise RuntimeError("Missing order message reference.")
    db.execute("UPDATE trx_payment_orders SET message_id=%s WHERE id=%s AND message_id IS NULL",
               (message_id, order_id))
