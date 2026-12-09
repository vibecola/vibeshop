"""Скачивание каталога Tilda (store.tildaapi.com/api/getproductslist).

Отличие от YML: фид не отдаётся одним файлом. В URL зашит срез
`slice`/`size`, ответ содержит `total` — сколько товаров в разделе всего.
Поэтому здесь не один GET, а обход срезов до `total`; результат склеивается в
один JSON той же формы, что и одиночный ответ, и кладётся в файл — дальше с ним
работает обычный парсер.

sha256 считается по СКЛЕЕННОМУ документу с товарами, отсортированными по uid:
Tilda может отдавать их в разном порядке, а нестабильный хэш означал бы полный
переимпорт каталога на каждом тике вместо `skipped_unchanged`.
"""

from __future__ import annotations

import hashlib
import json

import httpx

from catalog_importer.services import http_connect
from catalog_importer.services.feed_fetcher import (
    FeedFetchFailed,
    FeedFetchRetriable,
    FeedTooLarge,
    FetchResult,
    assert_public_host,
)

# Потолок числа запросов к одному источнику: страховка от бесконечного цикла,
# если Tilda начнёт игнорировать slice и всегда отдавать непустой первый срез.
# 1000 × _DEFAULT_SIZE = 100 000 товаров в разделе — заведомо выше реальных
# каталогов, но цикл всё равно конечен.
_MAX_SLICES = 1000

# Сколько товаров просим за раз, если в URL размер не указан.
_DEFAULT_SIZE = 100


async def fetch_tilda_feed(
    url: str,
    *,
    dest_path,
    max_mb: int,
    timeout_s: float,
    client: httpx.AsyncClient | None = None,
) -> FetchResult:
    parsed = httpx.URL(url)
    await assert_public_host(parsed)

    owns_client = client is None
    http = client or http_connect.new_client()
    try:
        return await _collect_slices(http, parsed, dest_path, max_mb, timeout_s)
    finally:
        if owns_client:
            await http.aclose()


async def _collect_slices(
    http: httpx.AsyncClient,
    url: httpx.URL,
    dest_path,
    max_mb: int,
    timeout_s: float,
) -> FetchResult:
    max_bytes = max_mb * 1024 * 1024
    size = _slice_size(url)
    url = _with_parts(url)

    products: list[dict] = []
    seen_uids: set = set()
    parts: list[dict] = []
    options: list[dict] = []
    total: int | None = None
    total_bytes = 0

    for slice_no in range(1, _MAX_SLICES + 1):
        payload, raw_len = await _get_slice(http, url, slice_no, size, timeout_s)
        total_bytes += raw_len
        if total_bytes > max_bytes:
            raise FeedTooLarge(f"каталог Tilda больше {max_bytes} байт")

        if total is None:
            total = _as_int(payload.get("total"))
        # parts/options приходят одинаковыми в каждом срезе — берём из первого
        # непустого, чтобы не зависеть от того, отдал ли их Tilda в срезе №1.
        if not parts and isinstance(payload.get("parts"), list):
            parts = payload["parts"]
        if not options and isinstance(payload.get("options"), list):
            options = payload["options"]

        batch = payload.get("products")
        if not isinstance(batch, list) or not batch:
            break

        for product in batch:
            uid = product.get("uid")
            # Дедуп по uid: на границе срезов Tilda может вернуть повтор, если
            # каталог изменился между запросами.
            if uid is not None and uid in seen_uids:
                continue
            if uid is not None:
                seen_uids.add(uid)
            products.append(product)

        if total is not None and len(products) >= total:
            break
        if len(batch) < size:
            # Неполный срез — дальше товаров нет, даже если total соврал.
            break
    else:
        # Не «проверьте ссылку»: ссылка рабочая, это либо гигантский раздел,
        # либо Tilda игнорирует slice и крутит один и тот же срез.
        raise FeedFetchFailed(
            f"каталог Tilda не закончился за {_MAX_SLICES} срезов "
            f"(> {_MAX_SLICES * _DEFAULT_SIZE} товаров) — раздел слишком большой "
            "или Tilda не отдаёт следующие страницы"
        )

    if not products:
        raise FeedFetchFailed("в разделе Tilda нет товаров")

    document = {
        "total": total if total is not None else len(products),
        "parts": parts,
        "options": options,
        "products": sorted(products, key=lambda p: str(p.get("uid", ""))),
    }
    body = json.dumps(document, ensure_ascii=False, sort_keys=True).encode("utf-8")
    if len(body) > max_bytes:
        raise FeedTooLarge(f"каталог Tilda больше {max_bytes} байт")

    dest_path.write_bytes(body)
    return FetchResult(
        path=dest_path,
        sha256=hashlib.sha256(body).hexdigest(),
        content_type="application/json",
    )


async def _get_slice(
    http: httpx.AsyncClient,
    url: httpx.URL,
    slice_no: int,
    size: int,
    timeout_s: float,
) -> tuple[dict, int]:
    request_url = url.copy_set_param("slice", str(slice_no)).copy_set_param("size", str(size))
    try:
        response = await http.get(
            request_url,
            follow_redirects=True,
            timeout=http_connect.request_timeout(timeout_s),
        )
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise FeedFetchRetriable(f"скачивание каталога Tilda не удалось: {exc}") from exc

    if 500 <= response.status_code <= 599:
        raise FeedFetchRetriable(f"Tilda вернула {response.status_code}")
    if not 200 <= response.status_code <= 299:
        raise FeedFetchFailed(f"Tilda вернула {response.status_code}")

    raw = response.content
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        # Ошибки Tilda приходят телом с кодом 200 («Wrong storepartuid»),
        # поэтому текст ответа важнее самой ошибки разбора.
        hint = raw[:120].decode("utf-8", "replace").strip()
        raise FeedFetchFailed(f"Tilda вернула не JSON: {hint}") from exc

    if not isinstance(payload, dict):
        raise FeedFetchFailed("Tilda вернула неожиданный формат ответа")
    return payload, len(raw)


def _with_parts(url: httpx.URL) -> httpx.URL:
    """Заставляет Tilda вернуть `parts` — дерево разделов.

    Без него у товаров не резолвится категория, все строки уходят в
    `no_category`, и импорт падает с «Ни один товар не записан». Ссылку копируют
    из devtools как получится, а решает тут ровно один параметр:
    `getcurrentpart=<storepartuid>`. Проверено на живом API — `getparts=true`
    сам по себе не делает ничего, `parts` приходит null.
    """
    store_part = (url.params.get("storepartuid") or "").strip()
    if not store_part:
        return url
    return url.copy_set_param("getcurrentpart", store_part)


def _slice_size(url: httpx.URL) -> int:
    size = _as_int(url.params.get("size"))
    if size is None or size <= 0:
        return _DEFAULT_SIZE
    return size


def _as_int(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None
