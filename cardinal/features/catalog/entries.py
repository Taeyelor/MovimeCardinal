import html
import re

from psycopg.rows import dict_row

from .availability import active_anime, active_title_sql
from .metadata import CatalogError
from .taxonomy import anime_code_values


MAX_LINKS = 20
CAPTION_LIMIT = 1024
MESSAGE_LIMIT = 4096
TAG = re.compile(r"<[^>]+>")


def escape_html(text):
    return html.escape(text, quote=False)


def plain_length(text):
    return len(text.encode("utf-16-le")) // 2


def visible_length(text):
    return plain_length(html.unescape(TAG.sub("", text)))


def get_catalog(connection, anime_id):
    anime = connection.cursor(row_factory=dict_row).execute(f"""
        SELECT title_fa,title_en,title_original,synopsis_fa,cover_path,release_year
        FROM animes WHERE id=%s AND {active_title_sql("animes.id")}
    """, (anime_id,)).fetchone()
    if anime is not None:
        anime["codes"] = anime_code_values(connection, anime_id)
    return anime


def display_title(anime):
    return anime["title_fa"] or anime["title_en"] or anime["title_original"]


HASHTAG_LIMIT = 10
NON_WORD = re.compile(r"[^\w]+", re.UNICODE)


def metadata_pairs(anime):
    codes = anime.get("codes") or {}
    season = (codes.get("season") or [None])[0]
    status = (codes.get("status") or [None])[0]
    age_rating = (codes.get("age_rating") or [None])[0]
    pairs = (
        ("نام فارسی", anime["title_fa"]), ("نام انگلیسی", anime["title_en"]),
        ("نام اصلی", anime["title_original"]),
        ("آغاز انتشار", " ".join(filter(None, (season,
                                             str(anime["release_year"] or ""))))),
        ("وضعیت", status),
        ("ژانرها", "، ".join(codes.get("genre", []))),
        ("تم‌ها", "، ".join(codes.get("theme", []))),
        ("سازندگان", "، ".join(codes.get("creator", []))),
        ("استودیوها", "، ".join(codes.get("studio", []))),
        ("منبع", "، ".join(codes.get("source_type", []))),
        ("ردهٔ سنی", age_rating),
    )
    return [(label, value) for label, value in pairs if value]


def metadata_block(pairs):
    return "\n".join(f"{label}: {escape_html(value)}" for label, value in pairs)


def compose_catalog(anime, synopsis, pairs, tags=""):
    title = f"<b>{escape_html(display_title(anime))}</b>"
    blocks = [title]
    if synopsis:
        blocks.append(f"<blockquote>{escape_html(synopsis)}</blockquote>")
    meta = metadata_block(pairs)
    if meta:
        blocks.append(meta)
    if tags:
        blocks.append(tags)
    return "\n\n".join(blocks)


def catalog_body(anime, *, synopsis=None):
    synopsis = anime["synopsis_fa"] if synopsis is None else synopsis
    return compose_catalog(anime, synopsis, metadata_pairs(anime))


def catalog_fit(anime, limit, *, tags=""):
    pairs = metadata_pairs(anime)
    synopsis = anime["synopsis_fa"] or ""
    text = compose_catalog(anime, synopsis, pairs, tags)
    if visible_length(text) <= limit:
        return text
    base = compose_catalog(anime, "", pairs, tags)
    if visible_length(base) > limit:
        meta = list(pairs)
        while meta and visible_length(compose_catalog(anime, "", meta, tags)) > limit:
            longest = max(range(len(meta)), key=lambda index: plain_length(meta[index][1]))
            meta.pop(longest)
        return compose_catalog(anime, "", meta, tags)
    budget = limit - visible_length(base) - 2
    return compose_catalog(anime, truncate_words(synopsis, budget), pairs, tags)


def hashtag(value):
    cleaned = NON_WORD.sub("_", value.strip()).strip("_")
    return f"#{cleaned}" if cleaned else None


def channel_hashtags(anime):
    codes = anime.get("codes") or {}
    tags, seen = [], set()
    for value in (*codes.get("genre", []), *codes.get("theme", [])):
        tag = hashtag(value)
        if tag and tag.casefold() not in seen:
            seen.add(tag.casefold())
            tags.append(tag)
    return tags[:HASHTAG_LIMIT]


def clip_units(text, max_units):
    total, out = 0, []
    for character in text:
        units = 2 if ord(character) > 0xFFFF else 1
        if total + units > max_units:
            break
        total += units
        out.append(character)
    return "".join(out)


def truncate_words(text, budget):
    if budget <= 0:
        return ""
    if plain_length(text) <= budget:
        return text
    clipped = clip_units(text, budget - 1)
    if not clipped:
        return ""
    if " " in clipped:
        boundary = clipped.rsplit(" ", 1)[0].rstrip()
        if boundary:
            clipped = boundary
    return clipped.rstrip() + "…"


def channel_post_text(anime, limit):
    return catalog_fit(anime, limit, tags=" ".join(channel_hashtags(anime)))


def save_links(connection, anime_id, targets, labels, removed):
    if len(targets) != len(labels):
        raise CatalogError("برای هر پیوند یک مقصد و عنوان وارد کنید.")
    links = []
    for index, (target, label) in enumerate(zip(targets, labels)):
        target, label = target.strip(), label.strip()
        if str(index) in removed or not (target or label):
            continue
        if not (target.isascii() and target.isdecimal() and len(target) <= 19 and 1 <= len(label) <= 64):
            raise CatalogError("مقصد و عنوان ۱ تا ۶۴ حرفی هر پیوند را وارد کنید.")
        target_id = int(target)
        if target_id == anime_id:
            raise CatalogError("انیمه نمی‌تواند به پست خودش پیوند بدهد.")
        if target_id >= 2**63 or not active_anime(connection, target_id):
            raise CatalogError("انیمهٔ مقصد پیدا نشد.")
        links.append((target_id, label))
    if len(links) > MAX_LINKS:
        raise CatalogError(f"حداکثر {MAX_LINKS} پیوند می‌توانید ثبت کنید.")
    connection.execute("DELETE FROM anime_links WHERE anime_id=%s", (anime_id,))
    for position, (target, label) in enumerate(links):
        connection.execute("""
            INSERT INTO anime_links(anime_id,target_anime_id,label,position) VALUES (%s,%s,%s,%s)
        """, (anime_id, target, label, position))


def link_blocker_reason(channel, chat_id, state, message):
    if state is None:
        return "هنوز منتشر نشده"
    if channel != chat_id:
        return "در کانال دیگری ثبت شده"
    if state != "sent" or message is None:
        return "ارسال هنوز قطعی نیست"
    return None


def publication_links(connection, anime_id, chat_id):
    links, blockers = [], []
    for anime_title, label, channel, state, message in connection.execute(f"""
        SELECT coalesce(a.title_fa,a.title_en), l.label, p.chat_id,p.state,p.message_id
        FROM anime_links l JOIN animes a ON a.id=l.target_anime_id
        LEFT JOIN telegram_publications p ON p.publication_key='anime:' || a.id
        WHERE l.anime_id=%s
          AND {active_title_sql("l.target_anime_id")}
        ORDER BY l.position
    """, (anime_id,)):
        reason = link_blocker_reason(channel, chat_id, state, message)
        if reason is None:
            links.append((label, message))
            continue
        blockers.append(f"{anime_title} — {reason}")
    return links, blockers


def publication_link_blockers(connection, anime_ids, chat_id):
    blockers = {}
    for anime_id, anime_title, label, channel, state, message in connection.execute(f"""
        SELECT l.anime_id, coalesce(a.title_fa,a.title_en), l.label, p.chat_id,p.state,p.message_id
        FROM anime_links l JOIN animes a ON a.id=l.target_anime_id
        LEFT JOIN telegram_publications p ON p.publication_key='anime:' || a.id
        WHERE l.anime_id=ANY(%s)
          AND {active_title_sql("l.target_anime_id")}
        ORDER BY l.anime_id, l.position
    """, (list(anime_ids),)):
        reason = link_blocker_reason(channel, chat_id, state, message)
        if reason is not None:
            blockers.setdefault(anime_id, []).append(f"{anime_title} — {reason}")
    return blockers


def require_publication_links(connection, anime_id, chat_id):
    links, blockers = publication_links(connection, anime_id, chat_id)
    if blockers:
        raise CatalogError("در انتظار پست مقصد: " + "؛ ".join(blockers))
    return links
