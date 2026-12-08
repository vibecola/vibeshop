from pathlib import Path

MIGRATION = Path("migrations/068_mobile_photo_generation_workflow.sql")
DROP_MIME_TYPE_MIGRATION = Path("migrations/069_drop_generated_photos_mime_type.sql")
BALANCE_CONSTRAINTS_MIGRATION = Path("migrations/070_photo_generation_balance_constraints.sql")
IDEMPOTENCY_MIGRATION = Path("migrations/071_photo_generation_account_scoped_idempotency.sql")
PRICING_MIGRATION = Path("migrations/109_photo_generation_pricing.sql")
PROMPT_TPL_MIGRATION = Path("migrations/111_photo_generation_prompt_templates.sql")
FLOW_TYPES_MIGRATION = Path("migrations/110_photo_generation_flow_types.sql")
TRYON_SETTINGS_MIGRATION = Path("migrations/116_photo_prompt_tryon_settings.sql")
PROVIDER_POLL_HEARTBEAT_MIGRATION = Path(
    "migrations/137_photo_generation_provider_poll_heartbeat.sql"
)


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def test_migration_drops_old_ai_generation_request_tables():
    sql = _sql()

    assert "DROP TABLE IF EXISTS customer.ai_photo_generation_request_products" in sql
    assert "DROP TABLE IF EXISTS customer.ai_photo_generation_requests" in sql


def test_migration_moves_ai_reference_tables_to_ai_schema():
    sql = _sql()

    assert "CREATE SCHEMA IF NOT EXISTS ai" in sql
    assert "ALTER TABLE IF EXISTS mydb.ai_photo_styles SET SCHEMA ai" in sql
    assert "ALTER TABLE IF EXISTS ai.ai_photo_styles RENAME TO photo_styles" in sql
    assert "ALTER TABLE IF EXISTS mydb.ai_building_types SET SCHEMA ai" in sql
    assert "ALTER TABLE IF EXISTS ai.ai_building_types RENAME TO building_types" in sql


def test_migration_adds_wallet_columns_to_oauth_accounts():
    sql = _sql()

    assert "ALTER TABLE customer.oauth_accounts" in sql
    assert "balance BIGINT NOT NULL DEFAULT 0" in sql
    assert "reserved_balance BIGINT NOT NULL DEFAULT 0" in sql
    assert "version BIGINT NOT NULL DEFAULT 0" in sql


def test_migration_creates_transactions_and_generation_tables():
    sql = _sql()

    assert "CREATE TABLE IF NOT EXISTS customer.transactions" in sql
    assert "idempotency_key TEXT NOT NULL UNIQUE" in sql
    assert "id              BIGSERIAL PRIMARY KEY" in sql
    assert "account_id      BIGINT NOT NULL REFERENCES customer.oauth_accounts" in sql
    assert "CREATE TABLE IF NOT EXISTS customer.photo_generation_jobs" in sql
    assert "CREATE TABLE IF NOT EXISTS customer.generated_photos" in sql
    assert "CREATE TABLE IF NOT EXISTS customer.photo_folders" in sql
    assert "gen_random_uuid" not in sql
    assert "pgcrypto" not in sql


def test_migration_keeps_selected_products_in_join_table():
    sql = _sql()

    assert "CREATE TABLE IF NOT EXISTS customer.photo_generation_job_products" in sql
    assert "generation_job_id BIGINT NOT NULL REFERENCES customer.photo_generation_jobs" in sql
    assert "product_id        INT NOT NULL REFERENCES mydb.products" in sql


def test_followup_migration_drops_generated_photo_mime_type():
    sql = DROP_MIME_TYPE_MIGRATION.read_text(encoding="utf-8")

    assert "ALTER TABLE customer.generated_photos" in sql
    assert "DROP COLUMN IF EXISTS mime_type" in sql


def test_followup_migration_adds_balance_constraints():
    sql = BALANCE_CONSTRAINTS_MIGRATION.read_text(encoding="utf-8")

    assert "oauth_accounts_balance_non_negative" in sql
    assert "CHECK (balance >= 0) NOT VALID" in sql
    assert "oauth_accounts_reserved_balance_non_negative" in sql
    assert "CHECK (reserved_balance >= 0) NOT VALID" in sql
    assert "oauth_accounts_reserved_balance_not_above_balance" in sql
    assert "CHECK (reserved_balance <= balance) NOT VALID" in sql


def test_followup_migration_scopes_idempotency_by_account():
    sql = IDEMPOTENCY_MIGRATION.read_text(encoding="utf-8")

    assert "DROP CONSTRAINT IF EXISTS photo_generation_jobs_idempotency_key_key" in sql
    assert "DROP CONSTRAINT IF EXISTS transactions_idempotency_key_key" in sql
    assert "ux_photo_generation_jobs_account_idempotency" in sql
    assert "ON customer.photo_generation_jobs(account_id, idempotency_key)" in sql
    assert "ux_transactions_account_idempotency" in sql
    assert "ON customer.transactions(account_id, idempotency_key)" in sql


def test_pricing_migration_creates_singleton_pricing_table():
    sql = PRICING_MIGRATION.read_text(encoding="utf-8")

    assert "CREATE TABLE IF NOT EXISTS ai.photo_generation_pricing" in sql
    assert "price       INTEGER NOT NULL CHECK (price >= 0)" in sql
    assert "photo_generation_pricing_singleton CHECK (id = 1)" in sql
    assert "INSERT INTO ai.photo_generation_pricing (id, price)" in sql
    assert "VALUES (1, 20)" in sql


def test_pricing_migration_adds_prompt_column_to_jobs():
    sql = PRICING_MIGRATION.read_text(encoding="utf-8")

    assert "ALTER TABLE customer.photo_generation_jobs" in sql
    assert "ADD COLUMN IF NOT EXISTS prompt TEXT" in sql


def test_prompt_templates_migration_creates_table():
    sql = PROMPT_TPL_MIGRATION.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS ai.photo_prompt_templates" in sql
    assert "REFERENCES mydb.rooms(id)" in sql
    assert "REFERENCES ai.building_types(id)" in sql
    assert "REFERENCES ai.photo_styles(id)" in sql
    assert "CHECK (scope IN ('interior', 'architecture'))" in sql


def test_prompt_templates_migration_scope_payload_check():
    sql = PROMPT_TPL_MIGRATION.read_text(encoding="utf-8")
    assert "scope = 'interior'" in sql
    assert "scope = 'architecture'" in sql
    assert "ux_photo_prompt_templates_interior" in sql
    assert "ux_photo_prompt_templates_architecture" in sql


def test_prompt_templates_migration_adds_resolved_prompt():
    sql = PROMPT_TPL_MIGRATION.read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS resolved_prompt TEXT" in sql


def test_prompt_templates_migration_grants_ai_readonly():
    sql = PROMPT_TPL_MIGRATION.read_text(encoding="utf-8")
    assert "GRANT SELECT ON ai.photo_prompt_templates TO ai_readonly" in sql


def test_flow_types_migration_adds_generation_type():
    sql = FLOW_TYPES_MIGRATION.read_text(encoding="utf-8")
    assert "generation_type TEXT NOT NULL DEFAULT 'redesign'" in sql
    assert "generation_type IN ('redesign', 'tryon', 'text')" in sql


def test_flow_types_migration_relaxes_mode_and_style():
    sql = FLOW_TYPES_MIGRATION.read_text(encoding="utf-8")
    assert "ALTER COLUMN mode DROP NOT NULL" in sql
    assert "ALTER COLUMN style_id DROP NOT NULL" in sql
    assert "DROP CONSTRAINT IF EXISTS photo_generation_jobs_mode_payload_check" in sql
    assert "photo_generation_jobs_type_payload_check" in sql


def test_flow_types_migration_is_idempotent():
    # ADD CONSTRAINT в Postgres не идемпотентен → каждый новый constraint
    # должен предваряться DROP CONSTRAINT IF EXISTS, чтобы повторный прогон не падал.
    sql = FLOW_TYPES_MIGRATION.read_text(encoding="utf-8")
    assert "DROP CONSTRAINT IF EXISTS photo_generation_jobs_generation_type_check" in sql
    assert "DROP CONSTRAINT IF EXISTS photo_generation_jobs_type_payload_check" in sql
    assert "DROP CONSTRAINT IF EXISTS photo_generation_job_products_box_check" in sql


def test_flow_types_migration_extends_job_products():
    sql = FLOW_TYPES_MIGRATION.read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS id BIGSERIAL" in sql
    assert "DROP CONSTRAINT IF EXISTS photo_generation_job_products_pkey" in sql
    assert "ADD PRIMARY KEY (id)" in sql
    assert "box_x + box_w <= 1" in sql
    assert "ux_photo_gen_job_products_no_box" in sql


def test_migration_116_seeds_tryon_prompt_settings():
    sql = TRYON_SETTINGS_MIGRATION.read_text(encoding="utf-8")
    assert "ai.photo_prompt_settings" in sql
    assert "base_tryon" in sql
    assert "tryon_products_instruction" in sql
    assert "{items}" in sql
    assert "ON CONFLICT" in sql and "DO NOTHING" in sql


def test_migration_137_adds_provider_poll_heartbeat():
    sql = PROVIDER_POLL_HEARTBEAT_MIGRATION.read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS provider_polled_at TIMESTAMPTZ" in sql
