from ...bot_messages import button, send, send_photo
from .availability import active_title_sql
from .covers import cover_path
from .entries import CAPTION_LIMIT, MESSAGE_LIMIT, catalog_body, catalog_fit, get_catalog, visible_length


PAGE_SIZE = 12


def catalog(connection, api, user_id, anime_id, after=0):
    anime = get_catalog(connection, anime_id)
    if not anime:
        return send(api, user_id, "این انیمه در دسترس نیست.")
    episodes = connection.execute("""
        SELECT id, episode_num FROM episodes
        WHERE anime_id = %s AND published_at IS NOT NULL AND episode_num > %s
        ORDER BY episode_num LIMIT %s
    """, (anime_id, after, PAGE_SIZE + 1)).fetchall()
    rows = [[button(f"قسمت {number}", f"episode:{episode_id}")]
            for episode_id, number in episodes[:PAGE_SIZE]]
    navigation = []
    if after:
        navigation.append(button("قسمت‌های اول", f"list:{anime_id}:0"))
    if len(episodes) > PAGE_SIZE:
        navigation.append(button("قسمت‌های بعدی", f"list:{anime_id}:{episodes[PAGE_SIZE - 1][1]}"))
    if navigation:
        rows.append(navigation)
    note = "\n\nهنوز قسمتی منتشر نشده است." if not episodes and not after else ""
    text = catalog_body(anime) + note
    if anime["cover_path"] and not after:
        try:
            path = cover_path(anime["cover_path"])
        except ValueError:
            path = None
        if path:
            if visible_length(text) <= CAPTION_LIMIT:
                return send_photo(api, user_id, path, text, rows, parse_mode="HTML")
            api.upload_photo(path, chat_id=user_id)
    send(api, user_id, catalog_fit(anime, MESSAGE_LIMIT - visible_length(note)) + note, rows,
         parse_mode="HTML")


def qualities(connection, api, user_id, episode_id):
    episode = connection.execute(f"""
        SELECT anime_id, episode_num FROM episodes WHERE id = %s AND published_at IS NOT NULL
        AND {active_title_sql("episodes.anime_id")}
    """, (episode_id,)).fetchone()
    if not episode:
        return send(api, user_id, "این قسمت در دسترس نیست.")
    heights = connection.execute("""
        SELECT height FROM renditions WHERE episode_id = %s AND archive_message_id IS NOT NULL
        ORDER BY height
    """, (episode_id,)).fetchall()
    anime_id, number = episode
    rows = []
    if heights:
        rows.append([button(f"{height}p", f"get:{episode_id}:{height}") for (height,) in heights])
    rows.append([button("گزارش مشکل این قسمت", f"report:{episode_id}")])
    rows.append([button("فهرست قسمت‌ها", f"list:{anime_id}:0")])
    text = (f"کیفیت قسمت {number} را انتخاب کنید." if heights
            else "هیچ کیفیتی برای این قسمت آماده نیست.")
    send(api, user_id, text, rows)


def list_animes(connection, api, user_id):
    rows = connection.execute(f"""
        SELECT a.id, coalesce(a.title_fa, a.title_en, a.title_original)
        FROM animes a
        WHERE {active_title_sql("a.id")}
          AND EXISTS (SELECT 1 FROM episodes e
                      WHERE e.anime_id = a.id AND e.published_at IS NOT NULL)
        ORDER BY a.id
        LIMIT 50
    """).fetchall()
    if not rows:
        return send(api, user_id, "هنوز انیمه‌ای برای نمایش نیست.")
    send(api, user_id, "انیمه‌ای را انتخاب کنید:",
         [[button(title, f"list:{anime_id}:0")] for anime_id, title in rows])
