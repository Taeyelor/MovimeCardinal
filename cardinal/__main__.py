import argparse
import json
import signal
from threading import Event

from .settings import Settings


def stop_event():
    stopped = Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stopped.set())
    return stopped


def main() -> None:
    parser = argparse.ArgumentParser(prog="cardinal")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate")
    admin = commands.add_parser("admin", help="Run the private operator panel")
    admin.add_argument("--port", type=int, default=8088)
    operator = commands.add_parser("admin-operator", help="Create, reset or disable an operator")
    operator.add_argument("username")
    access = operator.add_mutually_exclusive_group(required=True)
    access.add_argument("--disable", action="store_true")
    access.add_argument("--permission", action="append", choices=("content", "publish", "subscriptions"))
    for command in ("bot", "worker"):
        service = commands.add_parser(command)
        mode = service.add_mutually_exclusive_group()
        mode.add_argument("--check", action="store_true", help="Check service readiness and exit")
        if command == "bot":
            mode.add_argument("--local-api", action="store_true", help="Run the local Telegram Bot API")
    commands.add_parser("telegram-api", help="Run only the local Telegram Bot API")
    anime = commands.add_parser("add-anime")
    anime.add_argument("title")
    anime.add_argument("synopsis")
    anime.add_argument("--glossary", default="{}")
    episode = commands.add_parser("intake")
    episode.add_argument("anime_id", type=int)
    episode.add_argument("episode_num", type=int)
    episode.add_argument("video")
    subtitles = episode.add_mutually_exclusive_group()
    subtitles.add_argument("--subtitle")
    subtitles.add_argument("--subtitle-stream", type=int)
    review = commands.add_parser("review")
    review.add_argument("episode_id", type=int)
    review.add_argument("action", choices=("approve", "reject", "redo"))
    publish = commands.add_parser("publish")
    publish.add_argument("episode_id", type=int)
    publish.add_argument("--keep-local", action="store_true", help="Keep both local renditions")
    commands.add_parser("telegram-check")
    sales = commands.add_parser("trx-sales")
    sales.add_argument("state", choices=("status", "on", "off"))
    plan = commands.add_parser("trx-add-plan")
    plan.add_argument("name")
    plan.add_argument("amount_sun", type=int)
    plan.add_argument("duration_days", type=int)
    address = commands.add_parser("trx-add-address")
    address.add_argument("address")
    commands.add_parser("trx-pending-review")
    trx_review = commands.add_parser("trx-review")
    trx_review.add_argument("tx_id")
    trx_review.add_argument("--evidence", required=True)
    trx_resolution = trx_review.add_mutually_exclusive_group(required=True)
    trx_resolution.add_argument("--order-id", type=int)
    trx_resolution.add_argument("--settlement")
    reconciliation = commands.add_parser("reconcile-publication")
    reconciliation.add_argument("publication_key")
    resolution = reconciliation.add_mutually_exclusive_group(required=True)
    resolution.add_argument("--message-id", type=int)
    resolution.add_argument("--verified-absent", action="store_true")
    delivery_reconciliation = commands.add_parser("reconcile-delivery")
    delivery_reconciliation.add_argument("request_id")
    delivery_resolution = delivery_reconciliation.add_mutually_exclusive_group(required=True)
    delivery_resolution.add_argument("--message-id", type=int)
    delivery_resolution.add_argument("--verified-absent", action="store_true")
    args = parser.parse_args()
    if args.command == "telegram-api":
        from .local_bot_api import run_local_api

        try:
            run_local_api(stop_event())
        except (ValueError, RuntimeError, OSError) as error:
            parser.exit(2, f"{error}\n")
        return
    try:
        settings = Settings.from_env()
    except ValueError as error:
        parser.exit(2, f"{error}\n")

    from .db import check_database, migrate

    if args.command == "migrate":
        migrate(settings)
        return

    if args.command == "admin":
        try:
            from .admin import serve
        except ModuleNotFoundError as error:
            if error.name not in {"flask", "flask_wtf", "waitress"}:
                raise
            parser.exit(2, "Install the admin extra: python -m pip install -e '.[admin]'\n")
        try:
            serve(settings, args.port)
        except (ValueError, OSError) as error:
            parser.exit(2, f"{error}\n")
        return

    check_database(settings)
    if args.command == "admin-operator":
        from getpass import getpass
        from .admin import set_operator

        try:
            password = None if args.disable else getpass("Operator password: ")
            if password is not None and password != getpass("Confirm operator password: "):
                raise ValueError("Passwords do not match.")
            print(set_operator(settings, args.username, args.permission, password))
        except (ValueError, EOFError) as error:
            parser.exit(2, f"{error}\n")
        return
    if args.command in {"trx-sales", "trx-add-plan", "trx-add-address", "trx-pending-review", "trx-review"}:
        import psycopg

        from .trx_chain import review_transfer
        from .trx_orders import add_plan, sales_state, validate_address

        try:
            with psycopg.connect(settings.database_url) as connection:
                if args.command == "trx-sales":
                    print("on" if sales_state(connection, args.state) else "off")
                elif args.command == "trx-add-plan":
                    print(add_plan(connection, args.name, args.amount_sun, args.duration_days))
                elif args.command == "trx-add-address":
                    connection.execute("INSERT INTO trx_addresses (address) VALUES (%s) ON CONFLICT DO NOTHING",
                                       (validate_address(args.address),))
                elif args.command == "trx-pending-review":
                    for row in connection.execute("""
                        SELECT tx_id,address,amount_sun,suggested_order_id,order_id
                        FROM trx_transfers WHERE disposition='review' ORDER BY block_height,tx_id
                    """):
                        print(*row)
                else:
                    review_transfer(connection, args.tx_id, args.evidence, order_id=args.order_id,
                                    settlement=args.settlement)
        except (ValueError, psycopg.IntegrityError) as error:
            parser.exit(2, f"{error}\n")
        return
    if args.command == "reconcile-delivery":
        from .delivery import reconcile

        try:
            reconcile(settings, args.request_id, args.message_id)
        except ValueError as error:
            parser.exit(2, f"{error}\n")
        return
    if args.command in {"publish", "telegram-check", "reconcile-publication"}:
        import psycopg

        from .publication import check_channels, destinations, publish, reconcile
        from .telegram import Telegram, TelegramRejected, TelegramUncertain

        try:
            if args.command == "telegram-check":
                print(check_channels(Telegram.from_env(), *destinations()))
            elif args.command == "publish":
                publish(settings, args.episode_id, keep_local=args.keep_local)
            else:
                with psycopg.connect(settings.database_url) as connection:
                    reconcile(connection, args.publication_key, args.message_id)
        except (ValueError, TelegramRejected, TelegramUncertain) as error:
            parser.exit(2, f"{error}\n")
        return
    if args.command in {"add-anime", "intake", "review"}:
        import psycopg

        from .intake import IntakeError, add_anime, register
        from .render import RenderError, review

        try:
            with psycopg.connect(settings.database_url) as connection:
                if args.command == "add-anime":
                    record_id = add_anime(connection, args.title, args.synopsis, json.loads(args.glossary))
                elif args.command == "intake":
                    record_id = register(connection, args.anime_id, args.episode_num,
                                         args.video, args.subtitle, args.subtitle_stream)
                else:
                    review(connection, args.episode_id, args.action)
                    record_id = args.episode_id
        except (IntakeError, RenderError, json.JSONDecodeError) as error:
            parser.exit(2, f"{error}\n")
        print(record_id)
        return
    if args.check:
        print(f"{args.command}: PostgreSQL ready")
        return

    stopped = stop_event()
    print(f"{args.command}: PostgreSQL ready", flush=True)
    if args.command == "worker":
        from . import localize, render, trx_chain, trx_orders
        from .anime_access import process_episode
        from .anime_deletion import run_deletion
        from .delivery import delete_delivery
        from .intake import process
        from .jobs import run_workers
        from .admin_publish_job import run_catalog_refresh, run_publication
        from .telegram import Telegram
        from threading import Thread

        Thread(target=trx_chain.run, args=(settings, stopped), daemon=True).start()

        run_workers(settings, stopped, {
            "delete_delivery": delete_delivery,
            "trx_address": lambda payload: trx_orders.prepare(settings, payload["order_id"]),
            "trx_expire": lambda payload: trx_orders.expire(settings, payload["order_id"]),
            "trx_notice": lambda payload: trx_orders.expire(settings, payload["order_id"], Telegram.from_env()),
            "intake": lambda payload: process_episode(settings, process, payload["episode_id"]),
            "translate": lambda payload: process_episode(settings, localize.process, payload["episode_id"]),
            "proofread": lambda payload: process_episode(settings, localize.proofread, payload["episode_id"]),
            "render": lambda payload: process_episode(settings, render.process, payload["episode_id"],
                                                      payload.get("attempt", 1)),
            "admin_publish": lambda payload: run_publication(settings, payload),
            "admin_catalog_refresh": lambda payload: run_catalog_refresh(settings, payload),
            "anime_delete": lambda payload: run_deletion(settings, payload["anime_id"]),
        })
    elif args.local_api:
        from .local_bot_api import run_local_api

        try:
            run_local_api(stopped)
        except (ValueError, RuntimeError, OSError) as error:
            parser.exit(2, f"{error}\n")
    else:
        from .bot import run

        try:
            run(settings, stopped)
        except (ValueError, RuntimeError) as error:
            parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
