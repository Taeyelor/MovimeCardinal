ALTER TABLE episodes
    ADD COLUMN source_path text,
    ADD COLUMN subtitle_path text,
    ADD COLUMN subtitle_index integer CHECK (subtitle_index >= 0),
    ADD COLUMN extracted_ass text,
    ADD COLUMN intake_error text;
