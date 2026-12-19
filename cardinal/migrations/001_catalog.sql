CREATE TABLE animes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title_en text NOT NULL,
    title_fa text,
    synopsis text NOT NULL CHECK (length(trim(synopsis)) > 0),
    glossary jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(glossary) = 'object')
);

CREATE TABLE episodes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    anime_id bigint NOT NULL REFERENCES animes(id),
    episode_num integer NOT NULL CHECK (episode_num > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (anime_id, episode_num)
);

CREATE TABLE users (
    telegram_id bigint PRIMARY KEY,
    username text,
    sub_expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
