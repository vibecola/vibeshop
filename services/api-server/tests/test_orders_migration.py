from pathlib import Path

MIGRATION = Path("migrations/074_create_orders.sql")
ORDER_FLOW_MIGRATION = Path("migrations/075_update_orders_flow.sql")
CALL_AUDIT_MIGRATION = Path("migrations/079_restore_order_clarifying_and_call_audit.sql")
ORDER_IDEMPOTENCY_MIGRATION = Path("migrations/080_add_order_checkout_idempotency_key.sql")
ORDER_ITEM_AVATAR_MIGRATION = Path("migrations/081_backfill_order_item_snapshot_avatar.sql")
ORDER_IDEMPOTENCY_SCOPE_MIGRATION = Path(
    "migrations/082_fix_checkout_idempotency_unique_scope.sql"
)


def test_orders_migration_creates_dedicated_schema_and_tables():
    sql = MIGRATION.read_text(encoding="utf-8")

    assert "CREATE SCHEMA IF NOT EXISTS orders" in sql
    assert "CREATE TABLE IF NOT EXISTS orders.orders" in sql
    assert "CREATE TABLE IF NOT EXISTS orders.order_items" in sql
    assert "CREATE TABLE IF NOT EXISTS orders.order_status_history" in sql


def test_orders_migration_has_required_order_columns_and_constraints():
    sql = MIGRATION.read_text(encoding="utf-8")

    assert "customer_id      BIGINT NOT NULL" in sql
    assert "company_id       INT NOT NULL" in sql
    assert "REFERENCES customer.oauth_accounts(id)" in sql
    assert "REFERENCES mydb.companies(id)" in sql
    assert "manager_comment  TEXT" in sql
    assert "deleted_at       TIMESTAMPTZ" in sql
    assert "CHECK (status IN" in sql
    assert "'new'" not in sql
    assert "CHECK (type IN ('delivery', 'pickup'))" in sql


def test_orders_migration_has_snapshot_history_and_indexes():
    sql = MIGRATION.read_text(encoding="utf-8")

    assert "product_snapshot JSONB NOT NULL" in sql
    assert "comment                    TEXT" in sql
    assert "idx_orders_company_status" in sql
    assert "ON orders.orders(company_id, status)" in sql
    assert "idx_orders_company_created_at" in sql
    assert "ON orders.orders(company_id, created_at DESC)" in sql
    assert "idx_orders_customer_id" in sql
    assert "ON orders.orders(customer_id)" in sql


def test_order_flow_migration_keeps_clarifying_status_and_call_audit():
    sql = ORDER_FLOW_MIGRATION.read_text(encoding="utf-8")

    assert "'clarifying'" in sql
    assert "company_user_id INT REFERENCES mydb.users(id)" in sql


def test_call_audit_backfill_migration_is_idempotent():
    sql = CALL_AUDIT_MIGRATION.read_text(encoding="utf-8")

    assert "ADD COLUMN IF NOT EXISTS company_user_id" in sql
    assert "idx_order_calls_company_user_called_at" in sql


def test_order_checkout_idempotency_migration_adds_customer_scoped_unique_key():
    sql = ORDER_IDEMPOTENCY_MIGRATION.read_text(encoding="utf-8")

    assert "ADD COLUMN IF NOT EXISTS checkout_idempotency_key" in sql
    assert "CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_customer_checkout_idempotency_key" in sql
    assert "ON orders.orders(customer_id, checkout_idempotency_key)" in sql


def test_order_item_avatar_migration_backfills_snapshot_from_product_images():
    sql = ORDER_ITEM_AVATAR_MIGRATION.read_text(encoding="utf-8")

    assert "UPDATE orders.order_items" in sql
    assert "jsonb_set" in sql
    assert "'{avatar_url}'" in sql
    assert "FROM mydb.product_images" in sql
    assert "COALESCE(pi.thumbnail_url, pi.image_url)" in sql


def test_order_idempotency_scope_migration_allows_one_order_per_company():
    sql = ORDER_IDEMPOTENCY_SCOPE_MIGRATION.read_text(encoding="utf-8")

    assert "DROP INDEX IF EXISTS idx_orders_customer_checkout_idempotency_key" in sql
    assert "idx_orders_customer_checkout_company_idempotency_key" in sql
    assert "ON orders.orders(customer_id, checkout_idempotency_key, company_id)" in sql


COMPANY_ORDER_NUMBER_MIGRATION = Path("migrations/181_orders_company_order_number.sql")


def test_company_order_number_migration_adds_column_counter_and_unique_key():
    sql = COMPANY_ORDER_NUMBER_MIGRATION.read_text(encoding="utf-8")

    assert "ADD COLUMN IF NOT EXISTS company_order_number INT" in sql
    assert "CREATE TABLE IF NOT EXISTS orders.company_order_counters" in sql
    assert "REFERENCES mydb.companies(id)" in sql
    # Уникальность внутри компании: два заказа №7 у одного поставщика
    # обессмысливают нумерацию, ради которой всё и затевалось.
    assert "CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_company_order_number" in sql
    assert "ON orders.orders(company_id, company_order_number)" in sql


def test_company_order_number_migration_backfills_per_company_from_one():
    """Старые заказы получают номера в порядке создания, каждая компания с 1."""
    sql = COMPANY_ORDER_NUMBER_MIGRATION.read_text(encoding="utf-8")

    assert "ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY created_at ASC, id ASC)" in sql
    assert "UPDATE orders.orders o" in sql
    assert "INSERT INTO orders.company_order_counters (company_id, last_number)" in sql
    # Счётчик стартует с максимума уже проставленных номеров — иначе первый же
    # заказ после миграции столкнулся бы с существующим номером.
    assert "MAX(company_order_number)" in sql
