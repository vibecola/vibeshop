ALTER TABLE campaigns
    ADD COLUMN target_account_id bigint CHECK (target_account_id > 0),
    ADD COLUMN request_id uuid,
    ADD CONSTRAINT campaigns_target_request CHECK (
        (target_account_id IS NULL) = (request_id IS NULL)
    ),
    ADD CONSTRAINT campaigns_admin_request_key UNIQUE (created_by, request_id);
