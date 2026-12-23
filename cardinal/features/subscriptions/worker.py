import logging

import psycopg

from ...telegram import Telegram
from . import wallet_ops, wallet_settings
from .order_messages import refresh
from .trx_chain import run
from .trx_orders import expire, prepare


LOG = logging.getLogger(__name__)


def monitor(settings, stopped):
    while not stopped.is_set():
        try:
            with psycopg.connect(settings.database_url) as db:
                config = wallet_settings.load(db)
        except Exception as error:
            LOG.warning("Wallet settings could not be read (%s).", type(error).__name__)
            stopped.wait(10)
            continue
        if not config.chain_configured:
            stopped.wait(10)
            continue
        try:
            run(settings, stopped, wallet_settings.chain(config), config.start_height)
        except Exception as error:
            LOG.warning("TRON scan paused (%s); the cursor is retained.", type(error).__name__)
            stopped.wait(10)


def sweeper(settings, stopped):
    while not stopped.is_set():
        try:
            with psycopg.connect(settings.database_url) as db:
                wallet_ops.periodic_sweep(db)
        except Exception as error:
            LOG.warning("Wallet sweep scan paused (%s).", type(error).__name__)
        stopped.wait(60)


def prepare_order(settings, order_id):
    with psycopg.connect(settings.database_url, autocommit=True) as db:
        prepare(db, order_id, lambda _: wallet_ops.create_child_address(db))
        refresh(db, Telegram.from_env(), order_id)


def update_order(settings, order_id, api=None):
    with psycopg.connect(settings.database_url, autocommit=True) as db:
        expire(db, order_id)
        refresh(db, api if api is not None else Telegram.from_env(), order_id)


def sweep(settings, address):
    with psycopg.connect(settings.database_url, autocommit=True) as db:
        return wallet_ops.sweep_address(db, address)
