CREATE TABLE trx_sales (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    enabled boolean NOT NULL DEFAULT false
);
INSERT INTO trx_sales DEFAULT VALUES;

CREATE TABLE trx_plans (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    amount_sun bigint NOT NULL CHECK (amount_sun > 0),
    duration_days integer NOT NULL CHECK (duration_days BETWEEN 1 AND 3650),
    enabled boolean NOT NULL DEFAULT true
);

CREATE TABLE trx_payment_orders (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id text NOT NULL UNIQUE,
    telegram_id bigint NOT NULL REFERENCES users(telegram_id),
    plan_id bigint NOT NULL REFERENCES trx_plans(id),
    plan_name text NOT NULL,
    amount_sun bigint NOT NULL CHECK (amount_sun > 0),
    duration_days integer NOT NULL CHECK (duration_days > 0),
    window_seconds integer NOT NULL CHECK (window_seconds > 0),
    cooldown_seconds integer NOT NULL CHECK (cooldown_seconds > 0),
    state text NOT NULL DEFAULT 'preparing'
        CHECK (state IN ('preparing','open','expired','review','paid')),
    message_id bigint CHECK (message_id > 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz
);

CREATE TABLE trx_addresses (
    address text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE trx_allocations (
    order_id bigint PRIMARY KEY REFERENCES trx_payment_orders(id),
    address text NOT NULL REFERENCES trx_addresses(address),
    allocated_at timestamptz NOT NULL,
    reused boolean NOT NULL,
    release_after timestamptz NOT NULL,
    released_at timestamptz,
    CHECK (release_after > allocated_at),
    CHECK (released_at IS NULL OR released_at >= release_after)
);
CREATE UNIQUE INDEX trx_one_active_allocation ON trx_allocations(address) WHERE released_at IS NULL;
