ALTER TABLE devices ADD COLUMN session_device_id text;

CREATE UNIQUE INDEX devices_installation_secret_hash_idx
    ON devices (installation_secret_hash) WHERE installation_secret_hash IS NOT NULL;

CREATE INDEX devices_account_session_device_idx
    ON devices (account_id, COALESCE(session_device_id, installation_id));
