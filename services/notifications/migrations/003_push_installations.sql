ALTER TABLE devices
    ADD COLUMN installation_secret_hash bytea,
    ADD COLUMN consent boolean,
    ADD COLUMN metadata_updated_at timestamptz,
    DROP CONSTRAINT devices_login_generation_check,
    ADD CONSTRAINT devices_login_generation_check CHECK (login_generation >= 0),
    ADD CONSTRAINT devices_guest_has_credential CHECK (
        account_id > 0 OR (account_id = 0 AND installation_secret_hash IS NOT NULL AND consent IS NOT NULL)
    );
