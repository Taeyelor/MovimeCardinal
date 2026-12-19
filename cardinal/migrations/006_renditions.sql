ALTER TABLE episodes
    ADD COLUMN render_status text NOT NULL DEFAULT 'pending'
        CHECK (render_status IN ('pending', 'review', 'rejected', 'ready'));

CREATE TABLE renditions (
    episode_id bigint NOT NULL REFERENCES episodes(id),
    height integer NOT NULL CHECK (height IN (720, 1080)),
    local_path text NOT NULL,
    PRIMARY KEY (episode_id, height)
);
