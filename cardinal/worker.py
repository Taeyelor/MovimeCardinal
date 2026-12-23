from threading import Thread

from .features.catalog.availability import process_episode
from .features.catalog.deletion import run_deletion
from .features.delivery.operations import delete_delivery
from .features.ingestion import download, scheduler
from .features.localization import intake, localize, render
from .features.publication.worker import run_catalog_refresh, run_publication
from .features.subscriptions import worker as subscription_worker
from .features.support import bot_actions as support_bot
from .jobs import run_workers
from .telegram import Telegram


def _delete_delivery(payload):
    delete_delivery(payload, lambda **args: Telegram.from_env().call("deleteMessage", **args))


def handlers(settings):
    return {
        "delete_delivery": _delete_delivery,
        "trx_address": lambda payload: subscription_worker.prepare_order(settings, payload["order_id"]),
        "trx_expire": lambda payload: subscription_worker.update_order(settings, payload["order_id"]),
        "trx_notice": lambda payload: subscription_worker.update_order(settings, payload["order_id"], Telegram.from_env()),
        "wallet_sweep": lambda payload: subscription_worker.sweep(settings, payload["address"]),
        "support_reply": lambda payload: support_bot.deliver_reply(
            settings, payload["ticket_id"], payload["message_id"]),
        "intake": lambda payload: process_episode(settings, intake.process, payload["episode_id"]),
        "download": lambda payload: download.process(settings, payload),
        "rss_check": lambda payload: scheduler.check(settings, payload["anime_id"]),
        "translate": lambda payload: process_episode(settings, localize.process, payload["episode_id"]),
        "proofread": lambda payload: process_episode(settings, localize.proofread, payload["episode_id"]),
        "render": lambda payload: process_episode(settings, render.process, payload["episode_id"],
                                                  payload.get("attempt", 1)),
        "admin_publish": lambda payload: run_publication(settings, payload),
        "admin_catalog_refresh": lambda payload: run_catalog_refresh(settings, payload),
        "anime_delete": lambda payload: run_deletion(settings, payload["anime_id"]),
    }


def run(settings, stopped):
    Thread(target=subscription_worker.monitor, args=(settings, stopped), daemon=True).start()
    Thread(target=subscription_worker.sweeper, args=(settings, stopped), daemon=True).start()
    Thread(target=scheduler.monitor, args=(settings, stopped), daemon=True).start()
    run_workers(settings, stopped, handlers(settings))
