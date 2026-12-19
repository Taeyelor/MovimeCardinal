import psycopg


_ANIME_REFERENCE = frozenset({
    "a.id", "animes.id", "e.anime_id", "episodes.anime_id", "l.target_anime_id",
})


def active_title_sql(reference):
    if reference not in _ANIME_REFERENCE:
        raise ValueError("Expected a known anime ID column.")
    return f"NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id={reference})"


def deletion_requested(db, anime_id):
    return db.execute("SELECT 1 FROM anime_deletions WHERE anime_id=%s", (anime_id,)).fetchone() is not None


def active_anime(db, anime_id, *, update=False):
    sql = "SELECT id FROM animes WHERE id=%s FOR UPDATE" if update else "SELECT id FROM animes WHERE id=%s FOR SHARE"
    row = db.execute(sql, (anime_id,)).fetchone()
    return bool(row and not deletion_requested(db, anime_id))


def active_episode(db, episode_id):
    row = db.execute("SELECT anime_id FROM episodes WHERE id=%s", (episode_id,)).fetchone()
    return bool(row and active_anime(db, row[0]))


def process_episode(settings, handler, episode_id, *args):
    with psycopg.connect(settings.database_url) as db:
        if active_episode(db, episode_id):
            return handler(settings, episode_id, *args)
