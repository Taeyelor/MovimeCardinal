CREATE TABLE trx_wallet_settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    master_address text,
    master_key_encrypted text,
    chain_url text,
    chain_api_key text,
    genesis_hash text,
    start_height bigint CHECK (start_height IS NULL OR start_height >= 0),
    auto_sweep boolean NOT NULL DEFAULT true,
    sweep_threshold_sun bigint NOT NULL DEFAULT 1000000 CHECK (sweep_threshold_sun >= 0),
    fee_reserve_sun bigint NOT NULL DEFAULT 1000000 CHECK (fee_reserve_sun >= 0),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
INSERT INTO trx_wallet_settings DEFAULT VALUES;

CREATE TABLE trx_wallets (
    address text PRIMARY KEY,
    role text NOT NULL CHECK (role IN ('master','child')),
    key_encrypted text,
    balance_sun bigint NOT NULL DEFAULT 0 CHECK (balance_sun >= 0),
    balance_checked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

INSERT INTO trx_wallets (address, role)
SELECT address, 'child' FROM trx_addresses
ON CONFLICT (address) DO NOTHING;

CREATE TABLE trx_wallet_transfers (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('sweep','manual')),
    source_address text NOT NULL,
    destination_address text NOT NULL,
    amount_sun bigint NOT NULL CHECK (amount_sun > 0),
    status text NOT NULL DEFAULT 'sending' CHECK (status IN ('sending','sent','failed')),
    tx_id text,
    error text,
    dedupe_key text UNIQUE,
    operator_id bigint REFERENCES admin_operators(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz
);
CREATE INDEX trx_wallet_transfers_source ON trx_wallet_transfers(source_address, created_at DESC);

ALTER TABLE trx_payment_orders ADD COLUMN message_is_photo boolean NOT NULL DEFAULT false;
