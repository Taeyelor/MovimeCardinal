from psycopg.rows import dict_row

from .anime_access import active_anime
from .intake import IntakeError, SEASONS, STATUSES


MAX_LINKS = 20
CAPTION_LIMIT = 1024
MESSAGE_LIMIT = 4096


def get_catalog(connection, anime_id):
    return connection.cursor(row_factory=dict_row).execute("""
        SELECT title_fa,title_en,title_original,synopsis_fa,cover_path,release_year,
               release_season,status,genres,themes,creators,studios,source_type,age_rating
        FROM animes WHERE id=%s AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=animes.id)
    """, (anime_id,)).fetchone()


def display_title(anime):
    return anime["title_fa"] or anime["title_en"] or anime["title_original"]


def catalog_text(anime):
    labels = (
        ("نام فارسی", anime["title_fa"]), ("نام انگلیسی", anime["title_en"]),
        ("نام اصلی", anime["title_original"]),
        ("آغاز انتشار", " ".join(filter(None, (SEASONS.get(anime["release_season"]),
                                             str(anime["release_year"] or ""))))),
        ("وضعیت", STATUSES.get(anime["status"])),
        ("ژانرها", "، ".join(anime["genres"])), ("تم‌ها", "، ".join(anime["themes"])),
        ("سازندگان", "، ".join(f'{item["name"]} ({item["role"]})' for item in anime["creators"])),
        ("استودیوها", "، ".join(anime["studios"])), ("منبع", anime["source_type"]),
        ("ردهٔ سنی", anime["age_rating"]),
    )
    return "\n\n".join(filter(None, (
        display_title(anime), anime["synopsis_fa"],
        "\n".join(f"{label}: {value}" for label, value in labels if value),
    )))


def text_chunks(text, limit=MESSAGE_LIMIT):
    remaining = text
    while remaining:
        units = 0
        end = 0
        for character in remaining:
            units += 2 if ord(character) > 0xFFFF else 1
            if units > limit:
                break
            end += 1
        if end < len(remaining):
            newline = remaining.rfind("\n", 0, end)
            if newline >= end // 2:
                end = newline + 1
        chunk, remaining = remaining[:end].strip(), remaining[end:].lstrip()
        if chunk:
            yield chunk


def save_links(connection, anime_id, targets, labels, removed):
    if len(targets) != len(labels):
        raise IntakeError("برای هر پیوند یک مقصد و عنوان وارد کنید.")
    links = []
    for index, (target, label) in enumerate(zip(targets, labels)):
        target, label = target.strip(), label.strip()
        if str(index) in removed or not (target or label):
            continue
        if not (target.isascii() and target.isdecimal() and len(target) <= 19 and 1 <= len(label) <= 64):
            raise IntakeError("مقصد و عنوان ۱ تا ۶۴ حرفی هر پیوند را وارد کنید.")
        target_id = int(target)
        if target_id == anime_id:
            raise IntakeError("انیمه نمی‌تواند به پست خودش پیوند بدهد.")
        if target_id >= 2**63 or not active_anime(connection, target_id):
            raise IntakeError("انیمهٔ مقصد پیدا نشد.")
        links.append((target_id, label))
    if len(links) > MAX_LINKS:
        raise IntakeError(f"حداکثر {MAX_LINKS} پیوند می‌توانید ثبت کنید.")
    connection.execute("DELETE FROM anime_links WHERE anime_id=%s", (anime_id,))
    for position, (target, label) in enumerate(links):
        connection.execute("""
            INSERT INTO anime_links(anime_id,target_anime_id,label,position) VALUES (%s,%s,%s,%s)
        """, (anime_id, target, label, position))


def publication_links(connection, anime_id, chat_id):
    links, blockers = [], []
    for anime_title, label, channel, state, message in connection.execute("""
        SELECT coalesce(a.title_fa,a.title_en), l.label, p.chat_id,p.state,p.message_id
        FROM anime_links l JOIN animes a ON a.id=l.target_anime_id
        LEFT JOIN telegram_publications p ON p.publication_key='anime:' || a.id
        WHERE l.anime_id=%s
          AND NOT EXISTS (SELECT 1 FROM anime_deletions WHERE anime_id=l.target_anime_id)
        ORDER BY l.position
    """, (anime_id,)):
        if state is None:
            reason = "هنوز منتشر نشده"
        elif channel != chat_id:
            reason = "در کانال دیگری ثبت شده"
        elif state != "sent" or message is None:
            reason = "ارسال هنوز قطعی نیست"
        else:
            links.append((label, message))
            continue
        blockers.append(f"{anime_title} — {reason}")
    return links, blockers


def require_publication_links(connection, anime_id, chat_id):
    links, blockers = publication_links(connection, anime_id, chat_id)
    if blockers:
        raise IntakeError("در انتظار پست مقصد: " + "؛ ".join(blockers))
    return links
