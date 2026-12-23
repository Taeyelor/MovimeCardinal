import re
from logging import getLogger

import psycopg

from .bot_messages import button, send
from .features.catalog import browse
from .features.delivery import bot_actions as delivery
from .features.delivery.operations import POLL_LOCK
from .features.subscriptions import bot_actions as purchase
from .features.support import bot_actions as support
from .telegram import Telegram, TelegramRejected, TelegramUncertain


LOG = getLogger(__name__)
LANDING = (
    "به ربات خوش آمدید 👋\n\n"
    "برای دریافت قسمت‌ها از کانال ویترین روی «مشاهدهٔ جزئیات و قسمت‌ها» بزنید، "
    "یا از دکمه‌های زیر شروع کنید."
)
HELP = (
    "راهنمای ربات:\n"
    "• برای دریافت قسمت‌ها، از کانال ویترین روی «مشاهدهٔ جزئیات و قسمت‌ها» بزنید.\n"
    "• هر حساب یک قسمت آزمایشی رایگان دارد.\n"
    "• برای اشتراک، از /plans پلن را انتخاب و با TRX پرداخت کنید.\n"
    "• برای گزارش مشکل، از /report استفاده کنید یا در صفحهٔ هر قسمت «گزارش مشکل» را بزنید.\n"
    "• فایل‌های ارسالی پس از ۶۰ ثانیه حذف می‌شوند؛ فوراً به Saved Messages فوروارد کنید."
)
COMMANDS = (
    {"command": "start", "description": "شروع"},
    {"command": "plans", "description": "پلن‌های اشتراک"},
    {"command": "status", "description": "وضعیت اشتراک"},
    {"command": "report", "description": "گزارش مشکل"},
    {"command": "help", "description": "راهنما"},
)

CALLBACKS = (
    (re.compile(r"list:([1-9][0-9]{0,17}):([0-9]{1,10})"), browse.catalog, False),
    (re.compile(r"episode:([1-9][0-9]{0,17})"), browse.qualities, False),
    (re.compile(r"plan:([1-9][0-9]{0,17})"), purchase.start_order, True),
    (re.compile(r"trx:([1-9][0-9]{0,17})"), purchase.check_order, False),
    (re.compile(r"get:([1-9][0-9]{0,17}):(720|1080)"), delivery.send_episode, True),
    (re.compile(r"report:([1-9][0-9]{0,17})"), support.report_prompt, False),
    (re.compile(r"ticket:reply:([1-9][0-9]{0,17})"), support.reply_to_ticket, False),
    (re.compile(r"plans"), lambda connection, api, user_id: show_plans(connection, api, user_id), False),
    (re.compile(r"animes"), browse.list_animes, False),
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


def register_commands(api):
    try:
        api.call("setMyCommands", commands=list(COMMANDS))
    except (TelegramRejected, TelegramUncertain):
        LOG.warning("Telegram did not confirm the command menu.")


def command_name(text, bot_name):
    match = re.fullmatch(r"/([A-Za-z0-9_]+)(?:@([A-Za-z0-9_]+))?", text.strip())
    if not match or (match[2] and match[2].lower() != bot_name.lower()):
        return None
    return match[1].lower()


def show_plans(connection, api, user_id):
    if not purchase.plans(connection, api, user_id):
        send(api, user_id, "فروش اشتراک فعلاً فعال نیست.")


def landing(connection, api, user_id):
    rows = [[button("مشاهدهٔ انیمه‌ها", "animes")]]
    if purchase.selling(connection):
        rows.append([button("پلن‌های اشتراک", "plans")])
    send(api, user_id, LANDING, rows)


def dispatch(connection, api, update, bot_name):
    if "message" in update:
        message = update["message"]
        user_id = private_user(message, message.get("from", {}))
        text = message.get("text", "")
        if not user_id:
            return
        match = re.fullmatch(r"/start(?:@([A-Za-z0-9_]+))?(?: +anime_([1-9][0-9]{0,17}))?", text)
        if match and (not match[1] or match[1].lower() == bot_name.lower()):
            if match[2]:
                browse.catalog(connection, api, user_id, int(match[2]))
            else:
                landing(connection, api, user_id)
            return
        name = command_name(text, bot_name)
        if name == "plans":
            show_plans(connection, api, user_id)
        elif name == "help":
            send(api, user_id, HELP)
        elif name == "status":
            purchase.status(connection, api, user_id)
        elif name == "report":
            support.report_prompt(connection, api, user_id)
        elif name is None:
            support.handle_text(connection, api, user_id, text)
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
        register_commands(api)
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
