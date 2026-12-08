"""Typesense для общего поиска: scoped-ключ с вшитым `is_public:true`.

Ветки общего поиска несут `filter_by` клиента строкой. Админским ключом такой
фильтр искал бы по всему индексу, поэтому здесь свой клиент на том же ключе,
какой `/search/key` выдаёт приложению: Typesense сам складывает вшитый фильтр
с клиентским, и дописать `|| is_public:false` нечем.
"""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

import typesense

from app.services.search import SearchKeyService
from app.typesense.client import _build_client

# Ключ живёт час; меняем заранее, чтобы запрос не ушёл с истекающим.
_REFRESH_BEFORE_SECONDS = 600

_client: typesense.Client | None = None
_expires_at = 0
_lock = threading.Lock()


def _stale() -> bool:
    return _client is None or time.time() > _expires_at - _REFRESH_BEFORE_SECONDS


def _scoped_client() -> typesense.Client:
    global _client, _expires_at
    if _stale():
        with _lock:
            if _stale():
                key = SearchKeyService().generate_scoped_key()
                old, _client = _client, _build_client(api_key=key["key"])
                _expires_at = key["expires_at"]
                if old is not None:
                    old.api_call.close()
    return _client


async def scoped_multi_search(searches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    client = _scoped_client()
    response = await asyncio.to_thread(client.multi_search.perform, {"searches": searches}, {})
    return response["results"]
