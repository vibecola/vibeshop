from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "migrations"
    / "163_category_attributes_spec.sql"
)


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def test_migration_file_exists():
    assert MIGRATION.exists()


def test_wrapped_in_transaction():
    """Шапка файла — комментарий, поэтому BEGIN ищем как строку, а не как начало."""
    sql = _sql().strip()
    assert "BEGIN;" in sql
    assert sql.endswith("COMMIT;")


def test_required_flag_defaults_to_false():
    """Накат не делает обязательной ни одну из уже существующих связок."""
    sql = _sql()
    assert "ADD COLUMN IF NOT EXISTS is_required boolean NOT NULL DEFAULT false" in sql


def test_canonical_flag_defaults_to_false():
    """10 616 импортных значений после наката не становятся словарём."""
    sql = _sql()
    assert "ADD COLUMN IF NOT EXISTS is_canonical boolean NOT NULL DEFAULT false" in sql


def test_import_values_are_not_deleted():
    """Значения только помечаются: на них ссылаются товары через product_attributes."""
    sql = _sql()
    assert "DELETE FROM mydb.attribute_values" not in sql
    assert "TRUNCATE" not in sql


def test_canonical_index_is_partial():
    """Каноном будет полтора десятка строк из сотен — полный индекс здесь лишний."""
    sql = _sql()
    assert "idx_attribute_values_canonical" in sql
    assert "WHERE is_canonical" in sql


def test_bool_joins_value_types():
    sql = _sql()
    assert "CHECK (value_type IN ('color', 'enum', 'number', 'text', 'bool'))" in sql


def test_filter_type_gets_a_check():
    """Опечатка в filter_type — это характеристика, которой не видно на экране."""
    sql = _sql()
    assert "CHECK (filter_type IN ('checkbox', 'range', 'color', 'toggle'))" in sql


def test_old_checks_dropped_before_being_replaced():
    """Без DROP накат падает на существующем attributes_value_type_check."""
    sql = _sql()
    assert "DROP CONSTRAINT IF EXISTS attributes_value_type_check" in sql
    assert sql.index("DROP CONSTRAINT IF EXISTS attributes_value_type_check") < sql.index(
        "ADD CONSTRAINT attributes_value_type_check"
    )
