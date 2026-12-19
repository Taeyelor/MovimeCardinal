import os

import psycopg

from ...telegram import Telegram
from .order_messages import refresh
from .providers import TronChain, wallet_address
from .trx_chain import run
from .trx_orders import expire, prepare


def monitor(settings, stopped):
    if os.environ.get("CARDINAL_TRX_CHAIN_URL"):
        run(settings, stopped, TronChain.from_env(), int(os.environ["CARDINAL_TRX_START_HEIGHT"]))


def prepare_order(settings, order_id):
    with psycopg.connect(settings.database_url, autocommit=True) as db:
        prepare(db, order_id, wallet_address)
        refresh(db, Telegram.from_env(), order_id)


def update_order(settings, order_id, api=None):
    with psycopg.connect(settings.database_url, autocommit=True) as db:
        expire(db, order_id)
        refresh(db, api if api is not None else Telegram.from_env(), order_id)
