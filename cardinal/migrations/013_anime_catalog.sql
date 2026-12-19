ALTER TABLE animes
    ADD COLUMN title_original text,
    ADD COLUMN synopsis_en text CHECK (length(trim(synopsis_en)) > 0),
    ADD COLUMN synopsis_fa text,
    ADD COLUMN cover_path text,
    ADD COLUMN release_year integer CHECK (release_year BETWEEN 1800 AND 9999),
    ADD COLUMN release_season text CHECK (release_season IN ('spring', 'summer', 'autumn', 'winter')),
    ADD COLUMN status text CHECK (status IN ('upcoming', 'ongoing', 'completed', 'hiatus', 'cancelled')),
    ADD COLUMN genres jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(genres) = 'array'),
    ADD COLUMN themes jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(themes) = 'array'),
    ADD COLUMN creators jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(creators) = 'array'),
    ADD COLUMN studios jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(studios) = 'array'),
    ADD COLUMN source_type text,
    ADD COLUMN age_rating text;

UPDATE animes SET synopsis_en = synopsis;

CREATE TABLE anime_links (
    anime_id bigint NOT NULL REFERENCES animes(id) ON DELETE CASCADE,
    target_anime_id bigint NOT NULL REFERENCES animes(id),
    label text NOT NULL CHECK (length(trim(label)) BETWEEN 1 AND 64),
    position integer NOT NULL CHECK (position >= 0),
    PRIMARY KEY (anime_id, position),
    CHECK (anime_id <> target_anime_id)
);

CREATE INDEX anime_links_target_idx ON anime_links (target_anime_id);
