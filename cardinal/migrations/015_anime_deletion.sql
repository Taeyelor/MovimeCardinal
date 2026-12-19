CREATE TABLE anime_deletions (
    anime_id bigint PRIMARY KEY,
    title text NOT NULL,
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    remaining text
);

CREATE TABLE anime_deletion_steps (
    anime_id bigint NOT NULL REFERENCES anime_deletions(anime_id),
    step_key text NOT NULL,
    PRIMARY KEY (anime_id, step_key)
);

ALTER TABLE telegram_deliveries
    DROP CONSTRAINT telegram_deliveries_episode_id_height_fkey,
    ADD COLUMN rendition_episode_id bigint;

UPDATE telegram_deliveries SET rendition_episode_id = episode_id;

ALTER TABLE telegram_deliveries
    ADD FOREIGN KEY (rendition_episode_id, height) REFERENCES renditions(episode_id, height)
        ON DELETE SET NULL (rendition_episode_id),
    ADD CHECK (rendition_episode_id IS NULL OR rendition_episode_id = episode_id);

CREATE INDEX telegram_deliveries_rendition_idx
    ON telegram_deliveries (rendition_episode_id, height) WHERE rendition_episode_id IS NOT NULL;
