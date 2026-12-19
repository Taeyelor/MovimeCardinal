CREATE TABLE telegram_deliveries (
    request_id text PRIMARY KEY,
    telegram_id bigint NOT NULL REFERENCES users(telegram_id) CHECK (telegram_id > 0),
    episode_id bigint NOT NULL,
    height integer NOT NULL,
    is_trial boolean NOT NULL,
    state text NOT NULL CHECK (state IN ('sending', 'unknown', 'sent', 'rejected')),
    message_id bigint CHECK (message_id > 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (episode_id, height) REFERENCES renditions(episode_id, height),
    UNIQUE (telegram_id, message_id),
    CHECK ((state = 'sent') = (message_id IS NOT NULL))
);

CREATE UNIQUE INDEX telegram_trial_once ON telegram_deliveries (telegram_id)
    WHERE is_trial AND state <> 'rejected';
