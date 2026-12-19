CREATE TABLE telegram_publications (
    publication_key text PRIMARY KEY,
    chat_id bigint NOT NULL,
    state text NOT NULL CHECK (state IN ('sending', 'unknown', 'sent')),
    message_id bigint CHECK (message_id > 0),
    CHECK ((state = 'sent') = (message_id IS NOT NULL)),
    UNIQUE (chat_id, message_id)
);

ALTER TABLE episodes ADD COLUMN published_at timestamptz;
ALTER TABLE renditions ADD COLUMN archive_chat_id bigint,
    ADD COLUMN archive_message_id bigint,
    ADD CHECK ((archive_chat_id IS NULL) = (archive_message_id IS NULL));
