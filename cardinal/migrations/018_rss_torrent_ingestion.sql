ALTER TABLE animes
    ADD COLUMN rss_url text,
    ADD COLUMN release_day smallint CHECK (release_day BETWEEN 0 AND 6),
    ADD COLUMN rss_pattern text,
    ADD COLUMN rss_sample_title text,
    ADD COLUMN rss_pattern_state text CHECK (rss_pattern_state IN ('draft', 'active'));

ALTER TABLE episodes
    ADD COLUMN source_origin text NOT NULL DEFAULT 'manual'
        CHECK (source_origin IN ('manual', 'torrent')),
    ADD COLUMN download_state text
        CHECK (download_state IN ('pending', 'running', 'ready', 'failed')),
    ADD COLUMN download_error text,
    ADD COLUMN download_dir text;
