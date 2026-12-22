ALTER TABLE jobs ADD COLUMN progress_percent smallint CHECK (progress_percent BETWEEN 0 AND 100);
ALTER TABLE jobs ADD COLUMN progress_detail text;

CREATE TABLE render_settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    preset text NOT NULL,
    crf_720 smallint NOT NULL,
    crf_1080 smallint NOT NULL,
    threads smallint NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

INSERT INTO render_settings (preset, crf_720, crf_1080, threads)
VALUES ('fast', 26, 24, 2);
