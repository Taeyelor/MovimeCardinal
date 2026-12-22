from os import environ
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from psycopg.types.json import Jsonb

from ...jobs import enqueue
from .covers import NAME, root as cover_root
from ...coordination import PUBLICATION_LOCK
from .availability import deletion_requested
from ...telegram import Telegram, TelegramRejected, TelegramUncertain
from ..ingestion.paths import download_root


class CleanupPending(RuntimeError):
    def __init__(self, message, manual_step=None):
        super().__init__(message)
        self.manual_step = manual_step


def deletion_preview(db, anime_id):
    return db.execute("""
        SELECT coalesce(a.title_fa,a.title_en),
            (SELECT count(*) FROM episodes WHERE anime_id=a.id),
            (SELECT count(*) FROM anime_links WHERE target_anime_id=a.id),
            (SELECT count(*) FROM (
                SELECT chat_id,message_id FROM telegram_publications WHERE message_id IS NOT NULL
                    AND (publication_key='anime:' || a.id OR publication_key IN (
                        SELECT 'episode:' || e.id || ':' || height
                        FROM episodes e CROSS JOIN (VALUES (720),(1080)) heights(height)
                        WHERE e.anime_id=a.id))
                UNION
                SELECT r.archive_chat_id,r.archive_message_id FROM renditions r
                JOIN episodes e ON e.id=r.episode_id WHERE e.anime_id=a.id AND r.archive_message_id IS NOT NULL
            ) AS messages)
        FROM animes a WHERE a.id=%s
    """, (anime_id,)).fetchone()


def request_deletion(db, anime_id):
    if deletion_requested(db, anime_id):
        return anime_id
    if not db.execute("SELECT pg_try_advisory_xact_lock(%s)", (PUBLICATION_LOCK,)).fetchone()[0]:
        raise ValueError("عملیات انتشار در جریان است. پس از پایان دوباره تلاش کنید.")
    db.execute("SELECT pg_advisory_xact_lock(-%s::bigint)", (anime_id,))
    row = db.execute("""
        SELECT coalesce(title_fa,title_en) FROM animes WHERE id=%s FOR UPDATE
    """, (anime_id,)).fetchone()
    if row:
        db.execute("""
            INSERT INTO anime_deletions (anime_id,title) VALUES (%s,%s)
            ON CONFLICT (anime_id) DO NOTHING
        """, (anime_id, row[0]))
        enqueue(db, f"anime-delete:{anime_id}", "publication", "anime_delete", {"anime_id": anime_id})
    elif not deletion_requested(db, anime_id):
        raise ValueError("انیمه پیدا نشد.")
    return anime_id


def publication_rows(db, anime_id):
    return db.execute("""
        SELECT publication_key,chat_id,state,message_id FROM telegram_publications
        WHERE publication_key='anime:' || %s OR publication_key IN (
            SELECT 'episode:' || e.id || ':' || height FROM episodes e
            CROSS JOIN (VALUES (720),(1080)) heights(height) WHERE e.anime_id=%s)
        ORDER BY publication_key
    """, (anime_id, anime_id)).fetchall()


def has_step(db, anime_id, step):
    return db.execute("SELECT 1 FROM anime_deletion_steps WHERE anime_id=%s AND step_key=%s",
                      (anime_id, step)).fetchone() is not None


def save_step(db, anime_id, step):
    db.execute("""
        INSERT INTO anime_deletion_steps VALUES (%s,%s) ON CONFLICT DO NOTHING
    """, (anime_id, step))


def remove_button(markup, message):
    def points_to_target(button):
        url = urlsplit(button.get("url", ""))
        return (url.hostname == "t.me" and url.path.count("/") == 2
                and url.path.rsplit("/", 1)[1] == str(message))

    rows = [[button for button in row if not points_to_target(button)]
            for row in markup["inline_keyboard"]]
    return {"inline_keyboard": [row for row in rows if row]}


def remove_incoming_buttons(db, api, anime_id, chat, message):
    rows = db.execute("""
        SELECT publication_key,message_id,state,catalog_keyboard FROM telegram_publications
        WHERE chat_id=%s AND publication_key LIKE 'anime:%%'
          AND publication_key<>'anime:' || %s ORDER BY publication_key
    """, (chat, anime_id)).fetchall()
    for key, source, state, markup in rows:
        if state != "sent":
            raise CleanupPending(f"وضعیت انتشار {key} در کانال {chat} باید تعیین شود.")
        step = f"link:{chat}:{source}"
        if has_step(db, anime_id, step):
            continue
        if markup is None:
            raise CleanupPending(f"دکمه‌های پست {source} در کانال {chat} ثبت نشده‌اند. "
                                 f"بررسی کنید و فقط دکمهٔ مقصد {message} را در صورت وجود بردارید.", step)
        revised = remove_button(markup, message)
        if revised == markup:
            continue
        try:
            result = api.call("editMessageReplyMarkup", chat_id=chat, message_id=source, reply_markup=revised)
            if (not isinstance(result, dict) or result.get("message_id") != source
                    or result.get("chat", {}).get("id") != chat):
                raise TelegramUncertain("Missing message reference.")
        except TelegramRejected as error:
            if not error.not_modified:
                raise CleanupPending(f"اصلاح پیوند پست {source} در کانال {chat} رد شد. "
                                     f"دکمهٔ مقصد {message} را دستی بردارید و تأیید کنید.", step) from None
        except TelegramUncertain:
            raise CleanupPending(f"نتیجهٔ اصلاح پیوند پست {source} در کانال {chat} نامعلوم است.") from None
        with db.transaction():
            db.execute("UPDATE telegram_publications SET catalog_keyboard=%s WHERE publication_key=%s",
                       (Jsonb(revised), key))
            save_step(db, anime_id, step)


def clean_telegram(db, anime_id, api=None):
    records = publication_rows(db, anime_id)
    for key, chat, state, _ in records:
        if state != "sent":
            raise CleanupPending(f"وضعیت ارسال {key} در کانال {chat} نامعلوم است. "
                                 "از مسیر تعیین تکلیف انتشار، شناسهٔ پیام یا نبود آن را ثبت کنید.")
    archive = db.execute("""
        SELECT r.archive_chat_id,r.archive_message_id FROM renditions r
        JOIN episodes e ON e.id=r.episode_id WHERE e.anime_id=%s AND r.archive_message_id IS NOT NULL
    """, (anime_id,)).fetchall()
    if not records and not archive:
        return
    api = api if api is not None else Telegram.from_env()
    for key, chat, _, message in records:
        if key == f"anime:{anime_id}":
            remove_incoming_buttons(db, api, anime_id, chat, message)
    messages = dict.fromkeys([(chat, message) for _, chat, _, message in records] + archive)
    for chat, message in messages:
        step = f"delete:{chat}:{message}"
        if has_step(db, anime_id, step):
            continue
        try:
            if api.call("deleteMessage", chat_id=chat, message_id=message) is not True:
                raise TelegramUncertain("Missing deletion confirmation.")
        except TelegramRejected as error:
            if not error.message_missing:
                raise CleanupPending(f"حذف پیام {message} در کانال {chat} انجام نشد. "
                                     "در صورت حذف دستی، نبود پیام را تأیید کنید.", step) from None
        except TelegramUncertain:
            raise CleanupPending(f"نتیجهٔ حذف پیام {message} در کانال {chat} نامعلوم است.") from None
        save_step(db, anime_id, step)


def managed_files(db, anime_id):
    media_root = Path(environ.get("CARDINAL_MEDIA_DIR", "var/media")).resolve()
    covers_root = cover_root()
    episode_ids = [row[0] for row in db.execute("SELECT id FROM episodes WHERE anime_id=%s", (anime_id,))]
    protected = {Path(path).resolve() for (path,) in db.execute("""
        SELECT source_path FROM episodes WHERE source_path IS NOT NULL
        UNION SELECT subtitle_path FROM episodes WHERE subtitle_path IS NOT NULL
        UNION SELECT local_path FROM renditions WHERE NOT (episode_id=ANY(%s))
    """, (episode_ids,)) if path}
    protected.update((covers_root / name).resolve() for (name,) in db.execute(
        "SELECT cover_path FROM animes WHERE id<>%s AND cover_path IS NOT NULL", (anime_id,)
    ))
    files = set()
    for (path,) in db.execute("SELECT local_path FROM renditions WHERE episode_id=ANY(%s)", (episode_ids,)):
        candidate = Path(path).absolute()
        if candidate.resolve() in protected or not candidate.exists():
            continue
        if (candidate.resolve() != candidate or not candidate.is_relative_to(media_root)
                or candidate.suffix != ".mp4"):
            raise CleanupPending("مسیر یکی از خروجی‌ها خارج از پوشهٔ رسانهٔ مدیریت‌شده است.")
        files.add(candidate)
    for episode_id in episode_ids:
        directory = media_root / str(episode_id)
        if directory.is_symlink() or not directory.is_dir():
            continue
        for attempt in directory.iterdir():
            if attempt.name.isascii() and attempt.name.isdecimal() and attempt.is_dir() and not attempt.is_symlink():
                files.update(attempt / filename for filename in ("720.mp4", "1080.mp4"))
                for temporary in attempt.glob("render-*"):
                    if temporary.is_dir() and not temporary.is_symlink():
                        files.update(temporary / name for name in
                                     ("720.mp4", "1080.mp4", "subtitle.ass", "fonts/Vazirmatn.ttf"))
    downloads_root = download_root()
    for episode_id in episode_ids:
        directory = downloads_root / str(episode_id)
        if directory.is_symlink() or not directory.is_dir():
            continue
        for item in directory.rglob("*"):
            if item.is_file() or item.is_symlink():
                files.add(item.absolute())
    cover = db.execute("SELECT cover_path FROM animes WHERE id=%s", (anime_id,)).fetchone()[0]
    if cover:
        if not NAME.fullmatch(cover):
            raise CleanupPending("نام کاور با مسیرهای مدیریت‌شده سازگار نیست.")
        files.add(covers_root / cover)
    return files, protected


def finish_cleanup(db, anime_id):
    with db.transaction():
        db.execute("LOCK TABLE animes, episodes, renditions IN SHARE ROW EXCLUSIVE MODE")
        remove_files(db, anime_id)
        finalize_records(db, anime_id)


def remove_files(db, anime_id):
    files, protected = managed_files(db, anime_id)
    directories = set()
    for path in files:
        resolved = path.resolve()
        if resolved in protected:
            continue
        if resolved != path:
            raise CleanupPending("مسیر یکی از فایل‌ها پیوند نمادین است و نیاز به بررسی دارد.")
        if path.is_file():
            path.unlink()
            directories.add(path.parent)
        elif path.exists():
            raise CleanupPending("یکی از مسیرهای خروجی فایل معمولی نیست.")
    media_root = Path(environ.get("CARDINAL_MEDIA_DIR", "var/media")).resolve()
    for directory in sorted(directories, key=lambda path: len(path.parts), reverse=True):
        while directory.is_relative_to(media_root) and directory != media_root:
            if not directory.is_dir() or any(directory.iterdir()):
                break
            directory.rmdir()
            directory = directory.parent


def finalize_records(db, anime_id):
    publications = publication_rows(db, anime_id)
    db.execute("DELETE FROM telegram_publications WHERE publication_key=ANY(%s)",
               ([key for key, *_ in publications],))
    db.execute("DELETE FROM anime_links WHERE target_anime_id=%s", (anime_id,))
    db.execute("""
        DELETE FROM jobs WHERE
          (kind IN ('intake','translate','proofread','render','admin_publish','download')
           AND payload->>'episode_id' IN (SELECT id::text FROM episodes WHERE anime_id=%s))
          OR (kind IN ('admin_catalog_refresh','rss_check') AND payload->>'anime_id'=%s)
    """, (anime_id, str(anime_id)))
    db.execute("DELETE FROM renditions WHERE episode_id IN (SELECT id FROM episodes WHERE anime_id=%s)",
               (anime_id,))
    db.execute("DELETE FROM episodes WHERE anime_id=%s", (anime_id,))
    db.execute("DELETE FROM animes WHERE id=%s", (anime_id,))
    db.execute("""
        UPDATE anime_deletions SET completed_at=clock_timestamp(),remaining=NULL,manual_step=NULL
        WHERE anime_id=%s
    """, (anime_id,))


def run_deletion(settings, anime_id, api=None):
    with psycopg.connect(settings.database_url, autocommit=True) as db:
        db.execute("SELECT pg_advisory_lock(%s)", (PUBLICATION_LOCK,))
        if not db.execute("""
            SELECT 1 FROM anime_deletions WHERE anime_id=%s AND completed_at IS NULL
        """, (anime_id,)).fetchone():
            return
        try:
            clean_telegram(db, anime_id, api)
            finish_cleanup(db, anime_id)
        except CleanupPending as error:
            db.execute("UPDATE anime_deletions SET remaining=%s,manual_step=%s WHERE anime_id=%s",
                       (str(error), error.manual_step, anime_id))
        except (OSError, ValueError):
            db.execute("UPDATE anime_deletions SET remaining=%s,manual_step=NULL WHERE anime_id=%s",
                       ("تنظیمات تلگرام یا دسترسی به فایل‌های رسانه را بررسی و دوباره تلاش کنید.", anime_id))


def retry_deletion(db, anime_id, manual_step=None):
    if not db.execute("SELECT pg_try_advisory_xact_lock(%s)", (PUBLICATION_LOCK,)).fetchone()[0]:
        raise ValueError("عملیات در جریان است. دوباره تلاش کنید.")
    row = db.execute("""
        SELECT d.manual_step,j.id FROM anime_deletions d
        JOIN jobs j ON j.job_key='anime-delete:' || d.anime_id
        WHERE d.anime_id=%s AND d.completed_at IS NULL AND j.status IN ('done','failed')
        FOR UPDATE OF d,j
    """, (anime_id,)).fetchone()
    if not row:
        raise ValueError("پاک‌سازی قابل تکرار نیست یا هنوز در جریان است.")
    if manual_step is not None:
        if not manual_step or row[0] != manual_step:
            raise ValueError("این مورد دیگر منتظر تأیید دستی نیست.")
        save_step(db, anime_id, manual_step)
        if manual_step.startswith("link:"):
            _, chat, message = manual_step.split(":")
            db.execute("""
                UPDATE telegram_publications SET catalog_keyboard=NULL
                WHERE chat_id=%s AND message_id=%s AND publication_key LIKE 'anime:%%'
            """, (int(chat), int(message)))
    db.execute("""
        UPDATE jobs SET status='pending',attempts=0,lease_until=NULL,last_error=NULL,
            available_at=clock_timestamp() WHERE id=%s
    """, (row[1],))
    db.execute("UPDATE anime_deletions SET remaining=NULL,manual_step=NULL WHERE anime_id=%s", (anime_id,))
    return f"{anime_id}:{manual_step}" if manual_step else anime_id
