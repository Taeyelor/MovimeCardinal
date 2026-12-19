import re
from logging import getLogger

import psycopg

from .bot_messages import send
from .features.catalog import browse
from .features.delivery import bot_actions as delivery
from .features.delivery.operations import POLL_LOCK
from .features.subscriptions import bot_actions as purchase
from .telegram import Telegram, TelegramRejected, TelegramUncertain


LOG = getLogger(__name__)
WELCOME = "برای انتخاب انیمه، لینک آن را از کانال ویترین باز کنید."

CALLBACKS = (
    (re.compile(r"list:([1-9][0-9]{0,17}):([0-9]{1,10})"), browse.catalog, False),
    (re.compile(r"episode:([1-9][0-9]{0,17})"), browse.qualities, False),
    (re.compile(r"plan:([1-9][0-9]{0,17})"), purchase.start_order, True),
    (re.compile(r"trx:([1-9][0-9]{0,17})"), purchase.check_order, False),
    (re.compile(r"get:([1-9][0-9]{0,17}):(720|1080)"), delivery.send_episode, True),
)


def route_callback(connection, api, user_id, callback_id, data):
    for pattern, handler, uses_request_id in CALLBACKS:
        match = pattern.fullmatch(data)
        if match:
            if uses_request_id:
                return handler(connection, api, user_id, *map(int, match.groups()), request_id=callback_id)
            return handler(connection, api, user_id, *map(int, match.groups()))


def private_user(message, sender):
    chat = message.get("chat", {})
    return sender.get("id") if chat.get("type") == "private" and chat.get("id") == sender.get("id") else None


def dispatch(connection, api, update, bot_name):
    if "message" in update:
        message = update["message"]
        user_id = private_user(message, message.get("from", {}))
        text = message.get("text", "")
        if not user_id:
            return
        if text in {"/plans", f"/plans@{bot_name}"}:
            if not purchase.plans(connection, api, user_id):
                send(api, user_id, "فروش اشتراک فعلاً فعال نیست.")
            return
        match = re.fullmatch(r"/start(?:@([A-Za-z0-9_]+))?(?: +anime_([1-9][0-9]{0,17}))?", text)
        if match and (not match[1] or match[1].lower() == bot_name.lower()):
            if match[2]:
                browse.catalog(connection, api, user_id, int(match[2]))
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
    route_callback(connection, api, user_id, callback_id, callback.get("data", ""))


def run(settings, stopped, api=None):
    from .health import mark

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
            mark("bot")
            for update in updates:
                if stopped.is_set():
                    break
                try:
                    dispatch(connection, api, update, bot_name)
                except (TelegramRejected, TelegramUncertain):
                    LOG.warning("Telegram did not confirm a bot response.")
                offset = update["update_id"] + 1
