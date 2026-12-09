ALTER TABLE devices
    ADD COLUMN registration_key_hash bytea,
    ADD COLUMN registration_recovery bytea,
    ADD CONSTRAINT devices_registration_recovery_has_key CHECK (
        registration_recovery IS NULL OR registration_key_hash IS NOT NULL
    );

CREATE UNIQUE INDEX devices_registration_key_hash_idx
    ON devices (registration_key_hash) WHERE registration_key_hash IS NOT NULL;
