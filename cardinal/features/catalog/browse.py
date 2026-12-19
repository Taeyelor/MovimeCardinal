from ...bot_messages import button, send
from .availability import active_title_sql
from .covers import cover_path
from .entries import CAPTION_LIMIT, catalog_text, get_catalog, text_chunks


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
    text = catalog_text(anime) + note
    if anime["cover_path"] and not after:
        try:
            path = cover_path(anime["cover_path"])
        except ValueError:
            path = None
        if path:
            if len(text.encode("utf-16-le")) // 2 <= CAPTION_LIMIT:
                markup = {"reply_markup": {"inline_keyboard": rows}} if rows else {}
                return api.upload_photo(path, chat_id=user_id, caption=text, **markup)
            api.upload_photo(path, chat_id=user_id)
    chunks = list(text_chunks(text))
    for index, chunk in enumerate(chunks):
        send(api, user_id, chunk, rows if index == len(chunks) - 1 else None)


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
    if not heights:
        return send(api, user_id, "هیچ کیفیتی برای این قسمت آماده نیست.")
    anime_id, number = episode
    send(api, user_id, f"کیفیت قسمت {number} را انتخاب کنید.", [
        [button(f"{height}p", f"get:{episode_id}:{height}") for (height,) in heights],
        [button("فهرست قسمت‌ها", f"list:{anime_id}:0")],
    ])
