CREATE TABLE catalog_codes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL,
    value text NOT NULL CHECK (length(trim(value)) > 0),
    position integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, kind)
);

CREATE UNIQUE INDEX catalog_codes_kind_value_idx
    ON catalog_codes (kind, lower(trim(value)));

CREATE INDEX catalog_codes_kind_position_idx
    ON catalog_codes (kind, position, id);

CREATE TABLE anime_codes (
    anime_id bigint NOT NULL REFERENCES animes(id) ON DELETE CASCADE,
    code_id bigint NOT NULL,
    kind text NOT NULL,
    position integer NOT NULL DEFAULT 0,
    PRIMARY KEY (anime_id, code_id),
    FOREIGN KEY (code_id, kind) REFERENCES catalog_codes(id, kind) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX anime_codes_single_kind_idx
    ON anime_codes (anime_id, kind)
    WHERE kind IN ('season', 'status', 'age_rating');

CREATE INDEX anime_codes_code_idx ON anime_codes (code_id);
CREATE INDEX anime_codes_anime_kind_idx ON anime_codes (anime_id, kind, code_id);

-- Seed fixed season and status code lists with their Persian labels.
INSERT INTO catalog_codes (kind, value, position) VALUES
    ('season', 'بهار', 1),
    ('season', 'تابستان', 2),
    ('season', 'پاییز', 3),
    ('season', 'زمستان', 4),
    ('status', 'در انتظار پخش', 1),
    ('status', 'در حال پخش', 2),
    ('status', 'پایان‌یافته', 3),
    ('status', 'متوقف‌شده', 4),
    ('status', 'لغوشده', 5);

-- Extract distinct free-text values from existing anime metadata.
INSERT INTO catalog_codes (kind, value, position)
SELECT 'source_type', min(v), row_number() OVER (ORDER BY min(v))
FROM (
    SELECT trim(source_type) AS v FROM animes
    WHERE source_type IS NOT NULL AND trim(source_type) <> ''
) s
GROUP BY lower(v);

INSERT INTO catalog_codes (kind, value, position)
SELECT 'age_rating', min(v), row_number() OVER (ORDER BY min(v))
FROM (
    SELECT trim(age_rating) AS v FROM animes
    WHERE age_rating IS NOT NULL AND trim(age_rating) <> ''
) s
GROUP BY lower(v);

INSERT INTO catalog_codes (kind, value, position)
SELECT 'genre', min(v), row_number() OVER (ORDER BY min(v))
FROM (
    SELECT trim(elem.value) AS v FROM animes, jsonb_array_elements_text(genres) AS elem(value)
    WHERE trim(elem.value) <> ''
) s
GROUP BY lower(v);

INSERT INTO catalog_codes (kind, value, position)
SELECT 'theme', min(v), row_number() OVER (ORDER BY min(v))
FROM (
    SELECT trim(elem.value) AS v FROM animes, jsonb_array_elements_text(themes) AS elem(value)
    WHERE trim(elem.value) <> ''
) s
GROUP BY lower(v);

INSERT INTO catalog_codes (kind, value, position)
SELECT 'studio', min(v), row_number() OVER (ORDER BY min(v))
FROM (
    SELECT trim(elem.value) AS v FROM animes, jsonb_array_elements_text(studios) AS elem(value)
    WHERE trim(elem.value) <> ''
) s
GROUP BY lower(v);

INSERT INTO catalog_codes (kind, value, position)
SELECT 'creator', min(v), row_number() OVER (ORDER BY min(v))
FROM (
    SELECT trim(elem.value->>'name') AS v FROM animes, jsonb_array_elements(creators) AS elem(value)
    WHERE trim(coalesce(elem.value->>'name', '')) <> ''
) s
GROUP BY lower(v);

-- Backfill single-select fields.
INSERT INTO anime_codes (anime_id, code_id, kind, position)
SELECT a.id, c.id, 'season', 0
FROM animes a
JOIN catalog_codes c ON c.kind = 'season' AND c.value = CASE a.release_season
    WHEN 'spring' THEN 'بهار'
    WHEN 'summer' THEN 'تابستان'
    WHEN 'autumn' THEN 'پاییز'
    WHEN 'winter' THEN 'زمستان'
END
WHERE a.release_season IS NOT NULL;

INSERT INTO anime_codes (anime_id, code_id, kind, position)
SELECT a.id, c.id, 'status', 0
FROM animes a
JOIN catalog_codes c ON c.kind = 'status' AND c.value = CASE a.status
    WHEN 'upcoming' THEN 'در انتظار پخش'
    WHEN 'ongoing' THEN 'در حال پخش'
    WHEN 'completed' THEN 'پایان‌یافته'
    WHEN 'hiatus' THEN 'متوقف‌شده'
    WHEN 'cancelled' THEN 'لغوشده'
END
WHERE a.status IS NOT NULL;

INSERT INTO anime_codes (anime_id, code_id, kind, position)
SELECT a.id, c.id, 'source_type', 0
FROM animes a
JOIN catalog_codes c ON c.kind = 'source_type' AND lower(c.value) = lower(trim(a.source_type))
WHERE a.source_type IS NOT NULL AND trim(a.source_type) <> ''
ON CONFLICT (anime_id, code_id) DO NOTHING;

INSERT INTO anime_codes (anime_id, code_id, kind, position)
SELECT a.id, c.id, 'age_rating', 0
FROM animes a
JOIN catalog_codes c ON c.kind = 'age_rating' AND lower(c.value) = lower(trim(a.age_rating))
WHERE a.age_rating IS NOT NULL AND trim(a.age_rating) <> ''
ON CONFLICT (anime_id, code_id) DO NOTHING;

-- Backfill multi-select fields.
INSERT INTO anime_codes (anime_id, code_id, kind, position)
SELECT a.id, c.id, 'genre', (elem.ord - 1)::int
FROM animes a
CROSS JOIN LATERAL jsonb_array_elements_text(a.genres) WITH ORDINALITY AS elem(value, ord)
JOIN catalog_codes c ON c.kind = 'genre' AND lower(c.value) = lower(trim(elem.value))
WHERE trim(elem.value) <> ''
ON CONFLICT (anime_id, code_id) DO NOTHING;

INSERT INTO anime_codes (anime_id, code_id, kind, position)
SELECT a.id, c.id, 'theme', (elem.ord - 1)::int
FROM animes a
CROSS JOIN LATERAL jsonb_array_elements_text(a.themes) WITH ORDINALITY AS elem(value, ord)
JOIN catalog_codes c ON c.kind = 'theme' AND lower(c.value) = lower(trim(elem.value))
WHERE trim(elem.value) <> ''
ON CONFLICT (anime_id, code_id) DO NOTHING;

INSERT INTO anime_codes (anime_id, code_id, kind, position)
SELECT a.id, c.id, 'studio', (elem.ord - 1)::int
FROM animes a
CROSS JOIN LATERAL jsonb_array_elements_text(a.studios) WITH ORDINALITY AS elem(value, ord)
JOIN catalog_codes c ON c.kind = 'studio' AND lower(c.value) = lower(trim(elem.value))
WHERE trim(elem.value) <> ''
ON CONFLICT (anime_id, code_id) DO NOTHING;

INSERT INTO anime_codes (anime_id, code_id, kind, position)
SELECT a.id, c.id, 'creator', (elem.ord - 1)::int
FROM animes a
CROSS JOIN LATERAL jsonb_array_elements(a.creators) WITH ORDINALITY AS elem(value, ord)
JOIN catalog_codes c ON c.kind = 'creator'
    AND lower(c.value) = lower(trim(elem.value->>'name'))
WHERE trim(coalesce(elem.value->>'name', '')) <> ''
ON CONFLICT (anime_id, code_id) DO NOTHING;

-- Remove the old free-text metadata columns and constraints.
ALTER TABLE animes
    DROP COLUMN release_season,
    DROP COLUMN status,
    DROP COLUMN genres,
    DROP COLUMN themes,
    DROP COLUMN creators,
    DROP COLUMN studios,
    DROP COLUMN source_type,
    DROP COLUMN age_rating;
