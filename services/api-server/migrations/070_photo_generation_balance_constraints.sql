BEGIN;

ALTER TABLE customer.oauth_accounts
    ADD CONSTRAINT oauth_accounts_balance_non_negative
    CHECK (balance >= 0) NOT VALID;

ALTER TABLE customer.oauth_accounts
    ADD CONSTRAINT oauth_accounts_reserved_balance_non_negative
    CHECK (reserved_balance >= 0) NOT VALID;

ALTER TABLE customer.oauth_accounts
    ADD CONSTRAINT oauth_accounts_reserved_balance_not_above_balance
    CHECK (reserved_balance <= balance) NOT VALID;

COMMIT;
