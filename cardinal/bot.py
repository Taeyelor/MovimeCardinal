import re
from logging import getLogger

import psycopg

from .catalog import CAPTION_LIMIT, catalog_text, get_catalog, text_chunks
from .covers import cover_path
from .delivery import POLL_LOCK, deliver
from .telegram import Telegram, TelegramRejected, TelegramUncertain
from . import trx_chain, trx_orders


LOG = getLogger(__name__)
PAGE_SIZE = 12
WELCOME = "برای انتخاب انیمه، لینک آن را از کانال ویترین باز کنید."


def button(text, callback):
    return {"text": text, "callback_data": callback}


def send(api, chat_id, text, rows=None):
    if rows:
        api.call("sendMessage", chat_id=chat_id, text=text,
                 reply_markup={"inline_keyboard": rows})
    else:
        api.call("sendMessage", chat_id=chat_id, text=text)


def catalog(connection, api, user_id, anime_id, after=0):
    anime = get_catalog(connection, anime_id)
    if not anime:
        return send(api, user_id, "این انیمه در دسترس نیست.")
    episodes = connection.execute("""
        SELECT id, episode_num FROM episodes
        WHERE anime_id = %s AND published_at IS NOT NULL AND episode_num > %s
        ORDER BY episode_num LIMIT %s
    """, (anime_id, after, PAGE_SIZE + 1)).fetchall()
    rows = [[button(f"قسمت {number}", f"episode:{episode_id}")]
            for episode_id, number in episodes[:PAGE_SIZE]]
    navigation = []
    if after:
        navigation.append(button("قسمت‌های اول", f"list:{anime_id}:0"))
    if len(episodes) > PAGE_SIZE:
        navigation.append(button("قسمت‌های بعدی", f"list:{anime_id}:{episodes[PAGE_SIZE - 1][1]}"))
    if navigation:
        rows.append(navigation)
    note = "\n\nهنوز قسمتی منتشر نشده است." if not episodes and not after else ""
    text = catalog_text(anime) + note
    if anime["cover_path"] and not after:
        try:
            path = cover_path(anime["cover_path"])
        except ValueError:
            path = None
        if path:
            if len(text.encode("utf-16-le")) // 2 <= CAPTION_LIMIT:
                markup = {"reply_markup": {"inline_keyboard": rows}} if rows else {}
                return api.upload_photo(path, chat_id=user_id, caption=text, **markup)
            api.upload_photo(path, chat_id=user_id)
    chunks = list(text_chunks(text))
    for index, chunk in enumerate(chunks):
        send(api, user_id, chunk, rows if index == len(chunks) - 1 else None)


def qualities(connection, api, user_id, episode_id):
    episode = connection.execute("""
        SELECT anime_id, episode_num FROM episodes WHERE id = %s AND published_at IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=episodes.anime_id)
    """, (episode_id,)).fetchone()
    if not episode:
        return send(api, user_id, "این قسمت در دسترس نیست.")
    heights = connection.execute("""
        SELECT height FROM renditions WHERE episode_id = %s AND archive_message_id IS NOT NULL
        ORDER BY height
    """, (episode_id,)).fetchall()
    if not heights:
        return send(api, user_id, "هیچ کیفیتی برای این قسمت آماده نیست.")
    anime_id, number = episode
    send(api, user_id, f"کیفیت قسمت {number} را انتخاب کنید.", [
        [button(f"{height}p", f"get:{episode_id}:{height}") for (height,) in heights],
        [button("فهرست قسمت‌ها", f"list:{anime_id}:0")],
    ])


def private_user(message, sender):
    chat = message.get("chat", {})
    return sender.get("id") if chat.get("type") == "private" and chat.get("id") == sender.get("id") else None


def plans(connection, api, user_id):
    rows = trx_orders.plan_list(connection)
    if not rows:
        return False
    send(api, user_id, "پلن اشتراک را انتخاب کنید.", [
        [button(f"{name} | {days} روز | {trx_orders.format_amount(amount)} TRX", f"plan:{plan_id}")]
        for plan_id, name, amount, days in rows
    ])
    return True


def dispatch(connection, api, update, bot_name):
    if "message" in update:
        message = update["message"]
        user_id = private_user(message, message.get("from", {}))
        text = message.get("text", "")
        if not user_id:
            return
        if text in {"/plans", f"/plans@{bot_name}"}:
            if not plans(connection, api, user_id):
                send(api, user_id, "فروش اشتراک فعلاً فعال نیست.")
            return
        match = re.fullmatch(r"/start(?:@([A-Za-z0-9_]+))?(?: +anime_([1-9][0-9]{0,17}))?", text)
        if match and (not match[1] or match[1].lower() == bot_name.lower()):
            if match[2]:
                catalog(connection, api, user_id, int(match[2]))
            else:
                send(api, user_id, WELCOME)
        return
    callback = update.get("callback_query", {})
    user_id = private_user(callback.get("message", {}), callback.get("from", {}))
    if not user_id:
        return
    callback_id = callback["id"]
    try:
        api.call("answerCallbackQuery", callback_query_id=callback_id)
    except (TelegramRejected, TelegramUncertain):
        pass
    data = callback.get("data", "")
    if match := re.fullmatch(r"list:([1-9][0-9]{0,17}):([0-9]{1,10})", data):
        catalog(connection, api, user_id, int(match[1]), int(match[2]))
    elif match := re.fullmatch(r"episode:([1-9][0-9]{0,17})", data):
        qualities(connection, api, user_id, int(match[1]))
    elif match := re.fullmatch(r"plan:([1-9][0-9]{0,17})", data):
        order_id = trx_orders.begin(connection, callback_id, user_id, int(match[1]))
        if order_id is None:
            send(api, user_id, "این پلن فعلاً برای خرید در دسترس نیست.")
        else:
            trx_orders.refresh(connection, api, order_id, user_id)
    elif match := re.fullmatch(r"trx:([1-9][0-9]{0,17})", data):
        order_id = int(match[1])
        trx_chain.request_check(connection, order_id, user_id)
        trx_orders.refresh(connection, api, order_id, user_id)
    elif match := re.fullmatch(r"get:([1-9][0-9]{0,17}):(720|1080)", data):
        result = deliver(connection, api, callback_id, user_id, int(match[1]), int(match[2]))
        notice = {
            "no_trial": "سهمیهٔ آزمایشی در دسترس نیست و اشتراک فعالی ندارید.",
            "unavailable": "این کیفیت در دسترس نیست.",
            "rejected": "ارسال انجام نشد. می‌توانید دوباره تلاش کنید.",
            "unknown": "نتیجهٔ ارسال معلوم نیست و باید بررسی شود.",
        }.get(result)
        if notice:
            send(api, user_id, notice)
        if result == "no_trial":
            plans(connection, api, user_id)


def run(settings, stopped, api=None):
    api = api if api is not None else Telegram.from_env()
    with psycopg.connect(settings.database_url, autocommit=True) as connection:
        if not connection.execute("SELECT pg_try_advisory_lock(%s)", (POLL_LOCK,)).fetchone()[0]:
            raise ValueError("Another bot is already polling with this database.")
        bot_name = api.call("getMe")["username"]
        offset = None
        while not stopped.is_set():
            try:
                updates = api.call("getUpdates", timeout=20,
                                   allowed_updates=["message", "callback_query"],
                                   **({"offset": offset} if offset is not None else {}))
            except TelegramRejected as error:
                if error.code in {401, 403, 409}:
                    raise
                LOG.warning("Telegram polling was rejected; retrying.")
                stopped.wait(2)
                continue
            except TelegramUncertain:
                LOG.warning("Telegram polling timed out or was interrupted; retrying.")
                stopped.wait(2)
                continue
            for update in updates:
                if stopped.is_set():
                    break
                try:
                    dispatch(connection, api, update, bot_name)
                except (TelegramRejected, TelegramUncertain):
                    LOG.warning("Telegram did not confirm a bot response.")
                offset = update["update_id"] + 1
