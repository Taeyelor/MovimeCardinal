CREATE TABLE admin_operators (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text UNIQUE NOT NULL,
    password_hash text NOT NULL,
    permissions text[] NOT NULL,
    active boolean NOT NULL DEFAULT true
);

CREATE TABLE admin_sessions (
    token uuid PRIMARY KEY,
    operator_id bigint NOT NULL REFERENCES admin_operators(id),
    expires_at timestamptz NOT NULL
);

CREATE TABLE admin_login_limit (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    started_at timestamptz NOT NULL DEFAULT now(),
    failures integer NOT NULL DEFAULT 0
);
INSERT INTO admin_login_limit DEFAULT VALUES;

CREATE TABLE admin_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    operator_id bigint NOT NULL REFERENCES admin_operators(id),
    happened_at timestamptz NOT NULL DEFAULT now(),
    action text NOT NULL,
    subject text NOT NULL,
    outcome text NOT NULL
);
