ALTER TABLE episodes DROP CONSTRAINT episodes_source_origin_check;
ALTER TABLE episodes ADD CONSTRAINT episodes_source_origin_check
    CHECK (source_origin IN ('manual', 'torrent', 'direct'));
