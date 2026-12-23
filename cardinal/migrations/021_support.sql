CREATE TABLE support_tickets (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    telegram_id bigint NOT NULL REFERENCES users(telegram_id),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','answered','closed')),
    episode_id bigint REFERENCES episodes(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    closed_at timestamptz
);
CREATE INDEX support_tickets_status ON support_tickets(status, updated_at DESC);
CREATE INDEX support_tickets_user ON support_tickets(telegram_id, updated_at DESC);

CREATE TABLE support_messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id bigint NOT NULL REFERENCES support_tickets(id) ON DELETE CASCADE,
    author text NOT NULL CHECK (author IN ('user','operator','system')),
    operator_id bigint REFERENCES admin_operators(id),
    body text NOT NULL CHECK (length(trim(body)) > 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX support_messages_ticket ON support_messages(ticket_id, id);

CREATE TABLE support_pending (
    telegram_id bigint PRIMARY KEY,
    episode_id bigint REFERENCES episodes(id) ON DELETE SET NULL,
    ticket_id bigint REFERENCES support_tickets(id) ON DELETE SET NULL,
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL
);
