import pytest

from catalog_importer.config import Settings
from catalog_importer.services import postgres


def _settings() -> Settings:
    return Settings(
        db_host="127.0.0.1",
        db_port=6532,
        db_name="buildshop_db",
        db_user="catalog_importer",
        db_password="secret",
    )


def test_postgres_startup_error_message_is_actionable() -> None:
    message = postgres.postgres_startup_error_message(
        _settings(),
        ConnectionRefusedError("connection refused"),
    )

    assert "Не удалось подключиться к PostgreSQL" in message
    assert "host=127.0.0.1" in message
    assert "port=6532" in message
    assert "db=buildshop_db" in message
    assert "user=catalog_importer" in message
    assert "DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD" in message
    assert "secret" not in message


@pytest.mark.asyncio
async def test_create_postgres_pool_wraps_connection_errors(monkeypatch) -> None:
    async def fail_create_pool(*args, **kwargs):
        raise ConnectionRefusedError("connection refused")

    monkeypatch.setattr(postgres.asyncpg, "create_pool", fail_create_pool)

    with pytest.raises(
        postgres.PostgresStartupError,
        match="Не удалось подключиться к PostgreSQL",
    ):
        await postgres.create_postgres_pool(_settings(), min_size=1, max_size=2)
