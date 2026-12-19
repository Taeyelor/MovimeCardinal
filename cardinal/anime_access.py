import psycopg


def active_anime(db, anime_id, *, update=False):
    sql = "SELECT id FROM animes WHERE id=%s FOR UPDATE" if update else "SELECT id FROM animes WHERE id=%s FOR SHARE"
    row = db.execute(sql, (anime_id,)).fetchone()
    return bool(row and not db.execute(
        "SELECT 1 FROM anime_deletions WHERE anime_id=%s", (anime_id,)
    ).fetchone())


def active_episode(db, episode_id):
    row = db.execute("SELECT anime_id FROM episodes WHERE id=%s", (episode_id,)).fetchone()
    return bool(row and active_anime(db, row[0]))


def process_episode(settings, handler, episode_id, *args):
    with psycopg.connect(settings.database_url) as db:
        if active_episode(db, episode_id):
            return handler(settings, episode_id, *args)
