import os
import re
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from ...coordination import PUBLICATION_LOCK
from ..catalog.availability import active_title_sql
from ..catalog.entries import (CAPTION_LIMIT, MESSAGE_LIMIT, catalog_text, display_title,
                      get_catalog, require_publication_links, text_chunks)
from ..catalog.covers import PLACEHOLDER, cover_path
from ...telegram import Telegram, TelegramRejected, TelegramUncertain



def catalog_destination():
    catalog = int(os.environ.get("CARDINAL_CATALOG_CHAT_ID", ""))
    if catalog >= 0:
        raise ValueError("Set a negative numeric CARDINAL_CATALOG_CHAT_ID.")
    return catalog


def destinations():
    try:
        archive = int(os.environ.get("CARDINAL_ARCHIVE_CHAT_ID", ""))
        catalog = catalog_destination()
    except ValueError:
        raise ValueError("Set numeric CARDINAL_ARCHIVE_CHAT_ID and CARDINAL_CATALOG_CHAT_ID.") from None
    if archive >= 0 or catalog >= 0 or archive == catalog:
        raise ValueError("Set distinct Telegram channel IDs.")
    return archive, catalog


def check_channels(api, archive, catalog):
    return channel_identity(api, archive, catalog)[0]


def channel_identity(api, archive, catalog):
    bot = api.call("getMe")
    if not bot.get("is_bot") or not re.fullmatch(r"[A-Za-z0-9_]+", bot.get("username", "")):
        raise ValueError("Bot API did not return a valid bot identity.")
    catalog_username = None
    for chat_id in (archive, catalog):
        chat = api.call("getChat", chat_id=chat_id)
        member = api.call("getChatMember", chat_id=chat_id, user_id=bot["id"])
        if chat.get("type") != "channel" or (member.get("status") != "creator" and
                not (member.get("status") == "administrator" and member.get("can_post_messages"))):
            raise ValueError("The bot needs permission to post in both Telegram channels.")
        if chat_id == archive and (chat.get("username") or chat.get("active_usernames")):
            raise ValueError("The Telegram archive must be a private channel.")
        if chat_id == catalog:
            candidates = [chat.get("username"), *(chat.get("active_usernames") or [])]
            catalog_username = next((value for value in candidates
                                     if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_]+", value)), None)
    return bot["username"], catalog_username


def publish_once(connection, key, chat_id, send, *, has_photo=False, keyboard=None):
    with connection.transaction():
        inserted = connection.execute("""
            INSERT INTO telegram_publications (publication_key, chat_id, state, has_photo)
            VALUES (%s, %s, 'sending', %s) ON CONFLICT DO NOTHING RETURNING publication_key
        """, (key, chat_id, has_photo)).fetchone()
        if not inserted:
            saved_chat, state, message_id = connection.execute("""
                SELECT chat_id, state, message_id FROM telegram_publications WHERE publication_key = %s
            """, (key,)).fetchone()
            if saved_chat != chat_id:
                raise ValueError(f"Destination changed for {key}; review the previous publication.")
            if state == "sent":
                return message_id
            raise TelegramUncertain(f"Check the channel before reconciling {key}.")
    try:
        result = send()
        message_id = result.get("message_id") if isinstance(result, dict) else None
        chat = result.get("chat") if isinstance(result, dict) else None
        if (type(message_id) is not int or message_id <= 0 or not isinstance(chat, dict)
                or chat.get("id") != chat_id):
            raise TelegramUncertain(f"Missing Telegram message reference for {key}.")
    except TelegramRejected:
        connection.execute("""
            DELETE FROM telegram_publications WHERE publication_key = %s AND state = 'sending'
        """, (key,))
        raise
    except TelegramUncertain:
        connection.execute("""
            UPDATE telegram_publications SET state = 'unknown'
            WHERE publication_key = %s AND state = 'sending'
        """, (key,))
        raise
    if connection.execute("""
        UPDATE telegram_publications SET state = 'sent', message_id = %s, catalog_keyboard = %s
        WHERE publication_key = %s AND state = 'sending'
    """, (message_id, Jsonb(keyboard) if keyboard is not None else None, key)).rowcount != 1:
        raise TelegramUncertain(f"Publication changed while recording {key}.")
    return message_id


def reconcile(connection, key, message_id=None):
    if not connection.execute("SELECT pg_try_advisory_xact_lock(%s)", (PUBLICATION_LOCK,)).fetchone()[0]:
        raise ValueError("Wait for the current publication to finish.")
    if message_id is not None and message_id <= 0:
        raise ValueError("The verified Telegram message ID must be positive.")
    if message_id is None:
        cursor = connection.execute("""
            DELETE FROM telegram_publications WHERE publication_key = %s AND state IN ('sending','unknown')
        """, (key,))
    else:
        cursor = connection.execute("""
            UPDATE telegram_publications SET state = 'sent', message_id = %s
            WHERE publication_key = %s AND state IN ('sending','unknown')
        """, (message_id, key))
    if cursor.rowcount != 1:
        raise ValueError("The publication is not awaiting reconciliation.")


def publish(settings, episode_id, *, keep_local=False, api=None):
    with psycopg.connect(settings.database_url, autocommit=True) as lock:
        lock.execute("SELECT pg_advisory_lock(%s)", (PUBLICATION_LOCK,))
        _publish(settings, episode_id, keep_local=keep_local, api=api)


def catalog_post_payload(anime, anime_id, bot_name, channel_name, links, *, photo):
    if links and not channel_name:
        raise ValueError("کانال کاتالوگ برای پیوند به پست‌ها باید نام کاربری عمومی داشته باشد.")
    limit = CAPTION_LIMIT if photo else MESSAGE_LIMIT
    body = catalog_text(anime)
    size = len(body.encode("utf-16-le")) // 2
    if size > limit:
        excerpt = display_title(anime)
        if anime["synopsis_fa"]:
            excerpt += "\n\n" + anime["synopsis_fa"]
        body = next(text_chunks(excerpt, limit - 1)) + "…"
    rows = [[{"text": "مشاهدهٔ جزئیات و قسمت‌ها", "url": f"https://t.me/{bot_name}?start=anime_{anime_id}"}]]
    rows.extend([{"text": label, "url": f"https://t.me/{channel_name}/{message}"}]
                for label, message in links)
    return body, {"inline_keyboard": rows}


def refresh_catalog(settings, anime_id, api=None):
    archive, catalog = destinations()
    api = api or Telegram.from_env()
    key = f"anime:{anime_id}"
    with psycopg.connect(settings.database_url, autocommit=True) as connection:
        connection.execute("SELECT pg_advisory_lock(%s)", (PUBLICATION_LOCK,))
        post = connection.execute("""
            SELECT message_id,has_photo,catalog_keyboard FROM telegram_publications
            WHERE publication_key=%s AND chat_id=%s AND state='sent'
        """, (key, catalog)).fetchone()
        anime = get_catalog(connection, anime_id)
        if not post or not anime:
            raise ValueError("A confirmed catalog post in this channel is required.")
        message_id, has_photo, old_keyboard = post
        links = require_publication_links(connection, anime_id, catalog)
        bot_name, channel_name = channel_identity(api, archive, catalog)
        photo = cover_path(anime["cover_path"]) if anime["cover_path"] else PLACEHOLDER if has_photo else None
        body, markup = catalog_post_payload(anime, anime_id, bot_name, channel_name, links, photo=bool(photo))
        payload = {"chat_id": catalog, "message_id": message_id, "reply_markup": markup}
        connection.execute("UPDATE telegram_publications SET catalog_keyboard=NULL WHERE publication_key=%s", (key,))
        if photo and not has_photo:
            connection.execute("UPDATE telegram_publications SET has_photo=true WHERE publication_key=%s", (key,))
        try:
            if photo:
                result = api.upload_photo(photo, edit=True, caption=body, **payload)
            else:
                result = api.call("editMessageText", text=body, **payload)
        except TelegramRejected as error:
            if error.not_modified:
                connection.execute("UPDATE telegram_publications SET catalog_keyboard=%s WHERE publication_key=%s",
                                   (Jsonb(markup), key))
                return
            if old_keyboard is not None:
                connection.execute("UPDATE telegram_publications SET catalog_keyboard=%s WHERE publication_key=%s",
                                   (Jsonb(old_keyboard), key))
            if photo and not has_photo:
                connection.execute("UPDATE telegram_publications SET has_photo=false WHERE publication_key=%s", (key,))
            raise
        if (not isinstance(result, dict) or result.get("message_id") != message_id
                or not isinstance(result.get("chat"), dict) or result["chat"].get("id") != catalog):
            raise TelegramUncertain("Bot API did not confirm the original catalog message.")
        connection.execute("UPDATE telegram_publications SET catalog_keyboard=%s WHERE publication_key=%s",
                           (Jsonb(markup), key))


def episode_for_publication(connection, episode_id, *, for_update=False):
    lock = " FOR UPDATE" if for_update else ""
    row = connection.execute(f"""
        SELECT anime_id, episode_num, render_status, published_at
        FROM episodes WHERE id = %s
        AND {active_title_sql("episodes.anime_id")}{lock}
    """, (episode_id,)).fetchone()
    return row if row and row[2] == "ready" else None


def check_renditions(connection, api, episode_id, renditions):
    for height, path in renditions.items():
        key = f"episode:{episode_id}:{height}"
        existing = connection.execute("""
            SELECT state FROM telegram_publications WHERE publication_key = %s
        """, (key,)).fetchone()
        if not existing:
            try:
                api.check_video(path)
            except TelegramRejected as error:
                raise TelegramRejected(f"{height}p: {error}") from None


def archive_renditions(connection, api, archive, episode_id, episode_num, title, renditions):
    for height, path in sorted(renditions.items()):
        key = f"episode:{episode_id}:{height}"

        def upload():
            return api.upload_video(path, chat_id=archive,
                            caption=f"{title[:240]} | {episode_num} | {height}p\n{key}",
                            supports_streaming=True, disable_notification=True)

        message_id = publish_once(connection, key, archive, upload)
        connection.execute("""
            UPDATE renditions SET archive_chat_id = %s, archive_message_id = %s
            WHERE episode_id = %s AND height = %s
        """, (archive, message_id, episode_id, height))


def catalog_send(api, catalog, anime, anime_id, bot_name, channel_name, links):
    photo = cover_path(anime["cover_path"]) if anime["cover_path"] else None
    body, markup = catalog_post_payload(anime, anime_id, bot_name, channel_name, links, photo=bool(photo))

    def send():
        if photo:
            return api.upload_photo(photo, chat_id=catalog, caption=body, reply_markup=markup)
        return api.call("sendMessage", chat_id=catalog, text=body, reply_markup=markup)

    return send, bool(photo), markup


def remove_local_renditions(renditions):
    for path in renditions.values():
        Path(path).unlink(missing_ok=True)


def _publish(settings, episode_id, *, keep_local, api=None):
    archive, catalog = destinations()
    api = api or Telegram.from_env()
    with psycopg.connect(settings.database_url, autocommit=True) as connection:
        row = episode_for_publication(connection, episode_id)
        if not row:
            raise ValueError("Approve both renditions before publishing this episode.")
        if row[3] is not None:
            return
        anime_id, episode_num, _, _ = row
        catalog_post = connection.execute("""
            SELECT chat_id,state FROM telegram_publications WHERE publication_key=%s
        """, (f"anime:{anime_id}",)).fetchone()
        if catalog_post is None:
            links = require_publication_links(connection, anime_id, catalog)
        elif catalog_post != (catalog, "sent"):
            raise TelegramUncertain("Check the previous catalog publication before sending.")
        renditions = dict(connection.execute("""
            SELECT height, local_path FROM renditions WHERE episode_id = %s
        """, (episode_id,)))
        if set(renditions) != {720, 1080}:
            raise ValueError("Both renditions are required.")
        check_renditions(connection, api, episode_id, renditions)
        anime = get_catalog(connection, anime_id)
        title = display_title(anime)
        bot_name, channel_name = channel_identity(api, archive, catalog)
        if catalog_post is None:
            send_catalog, has_photo, markup = catalog_send(
                api, catalog, anime, anime_id, bot_name, channel_name, links,
            )
        archive_renditions(connection, api, archive, episode_id, episode_num, title, renditions)
        if catalog_post is None:
            publish_once(connection, f"anime:{anime_id}", catalog, send_catalog,
                         has_photo=has_photo, keyboard=markup)
        connection.execute("""
            UPDATE episodes SET published_at = now() WHERE id = %s AND published_at IS NULL
        """, (episode_id,))
        if not keep_local:
            remove_local_renditions(renditions)
