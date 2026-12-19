CREATE TABLE subscription_grants (
    confirmation_id uuid PRIMARY KEY,
    telegram_id bigint NOT NULL REFERENCES users(telegram_id),
    operator_id bigint NOT NULL REFERENCES admin_operators(id),
    granted_at timestamptz NOT NULL,
    days integer NOT NULL CHECK (days > 0),
    expires_at timestamptz NOT NULL
);

CREATE INDEX subscription_grants_user_history
    ON subscription_grants (telegram_id, granted_at DESC, confirmation_id);
