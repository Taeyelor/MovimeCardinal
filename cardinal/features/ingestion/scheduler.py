import re
from datetime import datetime
from zoneinfo import ZoneInfo

import psycopg

from ...jobs import enqueue
from . import feed, pattern


TEHRAN = ZoneInfo("Asia/Tehran")
POLL_SECONDS = 600
SCHEDULER_LOCK = 670284107


def due_days(now):
    today = now.weekday()
    return today, (today - 1) % 7


def slot_key(anime_id, now):
    return f"rss_check:{anime_id}:{now.date().isoformat()}:{now.hour:02d}:{now.minute // 10}"


def new_episodes(pattern_text, items):
    compiled = re.compile(pattern_text)
    found = {}
    for item in items:
        episode = pattern.extract_episode(compiled, item.title)
        if episode is None or episode in found:
            continue
        found[episode] = item
    return sorted(found.items())


def poll_once(settings, now=None):
    now = now or datetime.now(TEHRAN)
    today, yesterday = due_days(now)
    with psycopg.connect(settings.database_url, connect_timeout=5) as db:
        if not db.execute("SELECT pg_try_advisory_lock(%s)", (SCHEDULER_LOCK,)).fetchone()[0]:
            return 0
        try:
            rows = db.execute("""
                SELECT id FROM animes
                WHERE rss_pattern_state='active' AND rss_pattern IS NOT NULL
                  AND release_day IN (%s, %s)
                  AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=animes.id)
            """, (today, yesterday)).fetchall()
            for (anime_id,) in rows:
                enqueue(db, slot_key(anime_id, now), "timed", "rss_check", {"anime_id": anime_id})
            return len(rows)
        finally:
            db.execute("SELECT pg_advisory_unlock(%s)", (SCHEDULER_LOCK,))


def check(settings, anime_id):
    with psycopg.connect(settings.database_url) as db:
        row = db.execute("""
            SELECT rss_url, rss_pattern FROM animes
            WHERE id=%s AND rss_pattern_state='active' AND rss_pattern IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=animes.id)
        """, (anime_id,)).fetchone()
    if row is None or not row[0]:
        return
    rss_url, pattern_text = row
    episodes = new_episodes(pattern_text, feed.fetch_items(rss_url))
    if not episodes:
        return
    with psycopg.connect(settings.database_url) as db:
        for episode, item in episodes:
            try:
                source = item.download_source()
            except feed.FeedError:
                continue
            inserted = db.execute("""
                INSERT INTO episodes (anime_id, episode_num, source_origin, download_state)
                VALUES (%s, %s, 'torrent', 'pending')
                ON CONFLICT (anime_id, episode_num) DO NOTHING
                RETURNING id
            """, (anime_id, episode)).fetchone()
            if inserted is None:
                continue
            episode_id = inserted[0]
            enqueue(db, f"download:{episode_id}", "media", "download",
                    {"episode_id": episode_id, "source": source})


def monitor(settings, stopped):
    while not stopped.is_set():
        try:
            poll_once(settings)
        except Exception:
            pass
        stopped.wait(POLL_SECONDS)
