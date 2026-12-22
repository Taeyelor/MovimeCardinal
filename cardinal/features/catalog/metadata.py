from psycopg.types.json import Jsonb

from .availability import active_anime


class CatalogError(ValueError):
    pass


def add_anime(connection, title, synopsis, glossary):
    return save_anime(connection, title, synopsis, glossary)


CATALOG_FIELDS = (
    "title_fa", "title_original", "synopsis_fa", "cover_path", "release_year",
    "release_season", "status", "genres", "themes", "creators", "studios",
    "source_type", "age_rating", "rss_url", "release_day",
)
SEASONS = {"spring": "بهار", "summer": "تابستان", "autumn": "پاییز", "winter": "زمستان"}
STATUSES = {"upcoming": "در انتظار پخش", "ongoing": "در حال پخش",
            "completed": "پایان‌یافته", "hiatus": "متوقف‌شده", "cancelled": "لغوشده"}
WEEKDAYS = {5: "شنبه", 6: "یکشنبه", 0: "دوشنبه", 1: "سه‌شنبه",
            2: "چهارشنبه", 3: "پنجشنبه", 4: "جمعه"}


def save_anime(connection, title, synopsis, glossary, anime_id=None, *, metadata=None):
    if not title.strip() or not synopsis.strip() or not isinstance(glossary, dict):
        raise CatalogError("نام انگلیسی، توضیح مدل و واژه‌نامهٔ معتبر لازم است.")
    fields = {"title_en": title.strip(), "synopsis": synopsis.strip(),
              "synopsis_en": synopsis.strip(), "glossary": Jsonb(glossary)}
    metadata = metadata or {}
    for key in CATALOG_FIELDS:
        if key not in metadata:
            continue
        value = metadata[key]
        if key in {"genres", "themes", "studios"}:
            value = Jsonb([item.strip() for item in value if item.strip()])
        elif key == "creators":
            if any(not item["name"].strip() or not item["role"].strip() for item in value):
                raise CatalogError("نام و نقش هر سازنده را وارد کنید.")
            value = Jsonb([{field: item[field].strip() for field in ("name", "role")} for item in value])
        elif key == "release_year":
            try:
                value = int(value) if value else None
            except ValueError:
                raise CatalogError("سال انتشار باید عدد باشد.") from None
            if value is not None and not 1800 <= value <= 9999:
                raise CatalogError("سال انتشار معتبر نیست.")
        elif key == "release_day":
            if value in (None, ""):
                value = None
            else:
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    raise CatalogError("روز انتشار معتبر نیست.") from None
                if value not in WEEKDAYS:
                    raise CatalogError("روز انتشار معتبر نیست.")
        elif key == "rss_url":
            value = (value or "").strip() or None
            if value is not None and not value.lower().startswith(("http://", "https://")):
                raise CatalogError("نشانی فید RSS باید با http یا https شروع شود.")
        else:
            value = value.strip() or None if value is not None else None
            if ((key == "release_season" and value and value not in SEASONS)
                    or (key == "status" and value and value not in STATUSES)):
                raise CatalogError("فصل انتشار یا وضعیت اثر معتبر نیست.")
        fields[key] = value
    if anime_id is None:
        columns = ", ".join(fields)
        placeholders = ", ".join(["%s"] * len(fields))
        return connection.execute(f"INSERT INTO animes ({columns}) VALUES ({placeholders}) RETURNING id",
                                  tuple(fields.values())).fetchone()[0]
    assignments = ", ".join(f"{key}=%s" for key in fields)
    if not active_anime(connection, anime_id, update=True):
        raise CatalogError("انیمه در دسترس نیست.")
    row = connection.execute(f"UPDATE animes SET {assignments} WHERE id=%s RETURNING id",
                             (*fields.values(), anime_id)).fetchone()
    if row is None:
        raise CatalogError("انیمه پیدا نشد.")
    return row[0]
