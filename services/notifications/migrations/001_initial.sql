CREATE TABLE preferences (
    account_id bigint PRIMARY KEY,
    enabled boolean NOT NULL,
    updated_at timestamptz NOT NULL
);

CREATE TABLE account_revocations (
    account_id bigint PRIMARY KEY,
    revoked_at timestamptz NOT NULL
);

CREATE TABLE device_revocations (
    account_id bigint NOT NULL,
    installation_id text NOT NULL,
    revoked_at timestamptz NOT NULL,
    PRIMARY KEY (account_id, installation_id)
);

CREATE TABLE devices (
    installation_id text PRIMARY KEY,
    binding_id uuid NOT NULL DEFAULT gen_random_uuid(),
    account_id bigint NOT NULL,
    platform text NOT NULL CHECK (platform IN ('ios', 'android')),
    environment text NOT NULL CHECK (environment IN ('production', 'sandbox')),
    token text,
    active boolean NOT NULL DEFAULT true,
    os_allowed boolean NOT NULL,
    registered_at timestamptz NOT NULL,
    login_generation bigint NOT NULL CHECK (login_generation > 0),
    UNIQUE (platform, environment, token)
);

CREATE INDEX devices_account_idx ON devices (account_id);

CREATE TABLE campaigns (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title text NOT NULL,
    body text NOT NULL,
    deep_link text NOT NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by bigint NOT NULL,
    started_at timestamptz,
    started_by bigint
);

CREATE TABLE deliveries (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    campaign_id bigint NOT NULL REFERENCES campaigns (id),
    installation_id text NOT NULL,
    binding_id uuid NOT NULL,
    account_id bigint NOT NULL,
    test boolean NOT NULL DEFAULT false,
    test_payload jsonb,
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'accepted', 'skipped', 'failed')),
    available_at timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz,
    lease_id uuid,
    attempts integer NOT NULL DEFAULT 0,
    last_error text
);

CREATE UNIQUE INDEX deliveries_campaign_device_idx
    ON deliveries (campaign_id, installation_id) WHERE NOT test;
CREATE INDEX deliveries_claim_idx
    ON deliveries (available_at, id) WHERE status = 'pending';
CREATE INDEX deliveries_expiration_idx
    ON deliveries (expires_at, id) WHERE status = 'pending';
