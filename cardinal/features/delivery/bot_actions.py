from ...bot_messages import send
from ..subscriptions.bot_actions import plans
from .operations import deliver


def send_episode(connection, api, user_id, episode_id, height, *, request_id):
    result = deliver(connection, lambda **kwargs: api.call("copyMessage", **kwargs),
                     request_id, user_id, episode_id, height)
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
