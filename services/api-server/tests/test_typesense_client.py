"""Тесты клиентов Typesense (app/typesense/client.py)."""

from app.typesense.client import (
    close_typesense_clients,
    get_typesense_admin_client,
    get_typesense_client,
)


def test_clients_are_reused_per_process():
    """HTTP client pool is reused between separate get_* calls."""
    close_typesense_clients()
    try:
        request_client = get_typesense_client()
        admin_client = get_typesense_admin_client()

        assert get_typesense_client() is request_client
        assert get_typesense_admin_client() is admin_client
        assert request_client is not admin_client
    finally:
        close_typesense_clients()


def test_admin_client_does_not_retry():
    """
    Ретрай на миграциях схемы запрещён.

    Изменение схемы — долгая и неидемпотентная операция. Клиент отваливается
    по таймауту, ретраит и попадает в свой же ещё не доигравший запрос; сервер
    отвечает 422 «Another collection update operation is in progress», и
    настоящий результат первой попытки теряется. Так на проде 2026-07-16
    молча не раскатился stem=true для products.
    """
    assert get_typesense_admin_client().config.num_retries == 0


def test_admin_client_timeout_fits_schema_migration():
    """Пересчёт токенов products (23k документов) в 5 секунд не укладывается."""
    assert get_typesense_admin_client().config.connection_timeout_seconds >= 300


def test_request_path_client_stays_fast():
    """Клиент запросного пути не должен наследовать админский таймаут."""
    assert get_typesense_client().config.connection_timeout_seconds == 5
