CREATE TABLE trx_chain_cursor (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    block_height bigint NOT NULL CHECK (block_height >= 0),
    block_hash text NOT NULL,
    block_time timestamptz NOT NULL
);

CREATE TABLE trx_transfers (
    tx_id text PRIMARY KEY CHECK (tx_id ~ '^[0-9a-f]{64}$'),
    address text NOT NULL REFERENCES trx_addresses(address),
    amount_sun bigint NOT NULL CHECK (amount_sun > 0),
    block_height bigint NOT NULL,
    block_time timestamptz NOT NULL,
    suggested_order_id bigint REFERENCES trx_payment_orders(id),
    order_id bigint REFERENCES trx_payment_orders(id),
    disposition text NOT NULL CHECK (disposition IN ('review','credited','settled'))
);
CREATE INDEX trx_transfers_unsettled ON trx_transfers(address) WHERE disposition = 'review';
CREATE INDEX trx_transfers_order ON trx_transfers(order_id);

CREATE TABLE trx_activations (
    order_id bigint PRIMARY KEY REFERENCES trx_payment_orders(id),
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE trx_review_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tx_id text NOT NULL REFERENCES trx_transfers(tx_id),
    order_id bigint REFERENCES trx_payment_orders(id),
    action text NOT NULL,
    evidence text NOT NULL CHECK (length(trim(evidence)) > 0),
    settlement_reference text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE trx_checks (
    order_id bigint PRIMARY KEY REFERENCES trx_payment_orders(id),
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
