KINDS = (
    "season", "status", "source_type", "age_rating",
    "genre", "theme", "studio", "creator",
)
SINGLE_KINDS = ("season", "status", "age_rating")
MULTI_KINDS = ("source_type", "genre", "theme", "studio", "creator")
KIND_LABELS = {
    "season": "فصل",
    "status": "وضعیت اثر",
    "source_type": "نوع منبع",
    "age_rating": "ردهٔ سنی",
    "genre": "ژانر",
    "theme": "تم",
    "studio": "استودیو",
    "creator": "سازنده",
}

_AR_TO_FA = str.maketrans({"ي": "ی", "ك": "ک", "ـ": None})


def normalize(value):
    return " ".join(value.translate(_AR_TO_FA).split()).casefold()


def ensure_codes(connection, kind, values):
    if kind not in KINDS:
        raise ValueError("نوع کدینگ معتبر نیست.")
    existing = connection.execute(
        "SELECT id, value FROM catalog_codes WHERE kind=%s", (kind,)
    ).fetchall()
    index = {normalize(value): code_id for code_id, value in existing}
    position = connection.execute(
        "SELECT coalesce(max(position), 0) FROM catalog_codes WHERE kind=%s", (kind,)
    ).fetchone()[0]
    result = []
    for raw in values:
        value = (raw or "").strip()
        if not value:
            continue
        key = normalize(value)
        code_id = index.get(key)
        if code_id is None:
            position += 1
            row = connection.execute(
                "INSERT INTO catalog_codes (kind, value, position) VALUES (%s,%s,%s) "
                "ON CONFLICT (kind, lower(trim(value))) DO NOTHING RETURNING id",
                (kind, value, position),
            ).fetchone()
            if row is None:
                row = connection.execute(
                    "SELECT id FROM catalog_codes WHERE kind=%s "
                    "AND lower(trim(value))=lower(trim(%s))",
                    (kind, value),
                ).fetchone()
            code_id = row[0]
            index[key] = code_id
        if code_id not in result:
            result.append(code_id)
    return result


def save_anime_codes(connection, anime_id, selections):
    connection.execute("DELETE FROM anime_codes WHERE anime_id=%s", (anime_id,))
    for kind in KINDS:
        values = list(selections.get(kind) or [])
        if kind in SINGLE_KINDS:
            values = [value for value in values if (value or "").strip()][:1]
        for position, code_id in enumerate(ensure_codes(connection, kind, values)):
            connection.execute(
                "INSERT INTO anime_codes (anime_id, code_id, kind, position) "
                "VALUES (%s,%s,%s,%s)",
                (anime_id, code_id, kind, position),
            )


def load_anime_codes(connection, anime_id):
    rows = connection.execute("""
        SELECT c.kind, c.id, c.value
        FROM anime_codes ac JOIN catalog_codes c ON c.id = ac.code_id
        WHERE ac.anime_id = %s
        ORDER BY c.kind, ac.position, c.position, c.id
    """, (anime_id,)).fetchall()
    groups = {kind: [] for kind in KINDS}
    for kind, code_id, value in rows:
        groups[kind].append({"id": code_id, "value": value})
    return groups


def anime_code_values(connection, anime_id):
    return {kind: [item["value"] for item in items]
            for kind, items in load_anime_codes(connection, anime_id).items()}


def list_codes(connection, kind=None):
    if kind is None:
        return connection.execute(
            "SELECT id, kind, value, position FROM catalog_codes ORDER BY kind, position, id"
        ).fetchall()
    return connection.execute(
        "SELECT id, kind, value, position FROM catalog_codes WHERE kind=%s ORDER BY position, id",
        (kind,),
    ).fetchall()


def code_options(connection):
    options = {kind: [] for kind in KINDS}
    for kind, value in connection.execute(
            "SELECT kind, value FROM catalog_codes ORDER BY kind, position, id"):
        options[kind].append(value)
    return options


def add_code(connection, kind, value):
    if kind not in KINDS:
        raise ValueError("نوع کدینگ معتبر نیست.")
    if not (value or "").strip():
        raise ValueError("مقدار کدینگ را وارد کنید.")
    return ensure_codes(connection, kind, [value])[0]


def rename_code(connection, code_id, value):
    value = (value or "").strip()
    if not value:
        raise ValueError("مقدار کدینگ را وارد کنید.")
    row = connection.execute(
        "SELECT kind FROM catalog_codes WHERE id=%s FOR UPDATE", (code_id,)
    ).fetchone()
    if row is None:
        raise ValueError("کدینگ پیدا نشد.")
    duplicate = connection.execute(
        "SELECT 1 FROM catalog_codes WHERE kind=%s "
        "AND lower(trim(value))=lower(trim(%s)) AND id<>%s",
        (row[0], value, code_id),
    ).fetchone()
    if duplicate:
        raise ValueError("این مقدار قبلاً در همین دسته وجود دارد.")
    connection.execute("UPDATE catalog_codes SET value=%s WHERE id=%s", (value, code_id))
    return row[0]


def move_code(connection, code_id, direction):
    row = connection.execute(
        "SELECT kind FROM catalog_codes WHERE id=%s FOR UPDATE", (code_id,)
    ).fetchone()
    if row is None:
        raise ValueError("کدینگ پیدا نشد.")
    kind = row[0]
    ids = [item[0] for item in connection.execute(
        "SELECT id FROM catalog_codes WHERE kind=%s ORDER BY position, id", (kind,)
    ).fetchall()]
    index = ids.index(code_id)
    target = index - 1 if direction == "up" else index + 1
    if target < 0 or target >= len(ids):
        return False
    ids[index], ids[target] = ids[target], ids[index]
    for position, item_id in enumerate(ids, start=1):
        connection.execute("UPDATE catalog_codes SET position=%s WHERE id=%s", (position, item_id))
    return True


def delete_code(connection, code_id):
    used = connection.execute(
        "SELECT 1 FROM anime_codes WHERE code_id=%s LIMIT 1", (code_id,)
    ).fetchone()
    if used:
        raise ValueError("این کدینگ به انیمه‌ای متصل است و قابل حذف نیست.")
    row = connection.execute(
        "DELETE FROM catalog_codes WHERE id=%s RETURNING id", (code_id,)
    ).fetchone()
    if row is None:
        raise ValueError("کدینگ پیدا نشد.")
    return True
