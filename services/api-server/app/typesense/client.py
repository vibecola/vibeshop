"""Клиент Typesense для BuildShop."""

import threading

import typesense

from app.config import settings

_request_client: typesense.Client | None = None
_admin_client: typesense.Client | None = None
_bulk_client: typesense.Client | None = None
_client_lock = threading.Lock()


def _build_client(**overrides) -> typesense.Client:
    return typesense.Client(
        {
            "nodes": [
                {
                    "host": settings.TYPESENSE_HOST,
                    "port": settings.TYPESENSE_PORT,
                    "protocol": settings.TYPESENSE_PROTOCOL,
                }
            ],
            "api_key": settings.TYPESENSE_API_KEY or "",
            "connection_timeout_seconds": 5,
            **overrides,
        }
    )


def get_typesense_client() -> typesense.Client:
    """Возвращает общий request-path клиент и переиспользует его HTTP-пул."""
    global _request_client
    if _request_client is None:
        with _client_lock:
            if _request_client is None:
                _request_client = _build_client()
    return _request_client


def get_typesense_admin_client() -> typesense.Client:
    """
    Клиент для изменений схемы (setup_collections, миграции полей).

    Отличается от запросного двумя вещами, и обе обязательны.

    Таймаут: правка схемы заставляет Typesense пересчитать поле по всем
    документам коллекции — на products (23k) это заведомо дольше 5 секунд.

    Ретраи выключены: операция неидемпотентная и долгая, а httpx.TimeoutException
    у клиента считается поводом повторить запрос. Повтор попадает в свой же ещё
    не доигравший запрос, сервер отвечает 422 «Another collection update
    operation is in progress» — и этот 422 подменяет собой настоящий результат
    первой попытки, которая в это время продолжает работать. Именно так на проде
    2026-07-16 stem=true для products «упал» в лог варнингом, хотя причина была
    целиком на стороне клиента.
    """
    global _admin_client
    if _admin_client is None:
        with _client_lock:
            if _admin_client is None:
                _admin_client = _build_client(
                    connection_timeout_seconds=600,
                    num_retries=0,
                )
    return _admin_client


def get_typesense_bulk_client() -> typesense.Client:
    """
    Клиент для массовых операций над документами (ресинхронизация каталога).

    От запросного отличается тем же, чем и админский, и по тем же причинам.

    Таймаут: export/delete по filter_by и импорт батчами идут по всем документам
    компании или категории — у крупного поставщика это тысячи штук и заведомо
    дольше 5 секунд. Именно на этом 2026-08 пропал из выдачи весь каталог
    компании 16 (5838 товаров): resync_company_products сначала удалял документы
    по filter_by, удаление не укладывалось в 5 секунд, клиент отваливался по
    таймауту — и заливка обратно уже не выполнялась, потому что исключение
    ловилось внешним except. Сервер удаление при этом доводил до конца.

    Ретраи выключены: повтор попадает в свой же ещё не доигравший запрос и
    удваивает нагрузку ровно там, где её и так много.
    """
    global _bulk_client
    if _bulk_client is None:
        with _client_lock:
            if _bulk_client is None:
                _bulk_client = _build_client(
                    connection_timeout_seconds=120,
                    num_retries=0,
                )
    return _bulk_client


def close_typesense_clients() -> None:
    """Закрывает общие HTTP-пулы Typesense при остановке процесса."""
    global _request_client, _admin_client, _bulk_client
    with _client_lock:
        clients = [
            client
            for client in (_request_client, _admin_client, _bulk_client)
            if client
        ]
        _request_client = None
        _admin_client = None
        _bulk_client = None
    for client in clients:
        client.api_call.close()
