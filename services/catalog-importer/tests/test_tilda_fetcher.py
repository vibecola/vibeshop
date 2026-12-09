import json

import httpx
import pytest

from catalog_importer.services.feed_fetcher import (
    FeedBlocked,
    FeedFetchFailed,
    FeedFetchRetriable,
    FeedTooLarge,
)
from catalog_importer.services.tilda_fetcher import fetch_tilda_feed

pytestmark = pytest.mark.asyncio

# Литеральный публичный IP — проходит SSRF-гард без DNS, MockTransport перехватывает.
_URL = "http://8.8.8.8/api/getproductslist/?storepartuid=1&recid=2&size=2"


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _product(uid: int) -> dict:
    return {"uid": uid, "title": f"Товар {uid}", "price": "100"}


def _slices_handler(pages: dict[int, list[dict]], *, total: int, calls: list[int]):
    def handler(request):
        slice_no = int(request.url.params.get("slice"))
        calls.append(slice_no)
        return httpx.Response(
            200,
            json={
                "total": total,
                "parts": [{"uid": 10, "title": "Раздел", "path": ["Раздел"]}],
                "options": [],
                "products": pages.get(slice_no, []),
            },
        )

    return handler


async def test_collects_all_slices(tmp_path):
    calls: list[int] = []
    pages = {1: [_product(1), _product(2)], 2: [_product(3), _product(4)], 3: [_product(5)]}
    dest = tmp_path / "feed.json"

    async with _client(_slices_handler(pages, total=5, calls=calls)) as client:
        result = await fetch_tilda_feed(_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)

    document = json.loads(dest.read_text(encoding="utf-8"))
    assert [p["uid"] for p in document["products"]] == [1, 2, 3, 4, 5]
    assert document["total"] == 5
    assert document["parts"][0]["title"] == "Раздел"
    assert calls == [1, 2, 3]
    assert result.content_type == "application/json"


async def test_forces_getcurrentpart_so_tilda_returns_parts(tmp_path):
    """Без getcurrentpart=<storepartuid> Tilda отдаёт parts=null, у товаров не
    резолвится категория и импорт падает с «Ни один товар не записан».
    getparts=true, который обычно есть в скопированной ссылке, не помогает."""
    seen: list[str] = []

    def handler(request):
        seen.append(request.url.params.get("getcurrentpart"))
        return httpx.Response(
            200,
            json={"total": 1, "parts": [], "products": [_product(1)]},
        )

    url = "http://8.8.8.8/api/getproductslist/?storepartuid=389591337112&recid=2&getparts=true"
    async with _client(handler) as client:
        await fetch_tilda_feed(
            url, dest_path=tmp_path / "f.json", max_mb=10, timeout_s=5, client=client
        )

    assert seen == ["389591337112"]


async def test_keeps_url_untouched_without_storepartuid(tmp_path):
    seen: list[str | None] = []

    def handler(request):
        seen.append(request.url.params.get("getcurrentpart"))
        return httpx.Response(200, json={"total": 1, "products": [_product(1)]})

    async with _client(handler) as client:
        await fetch_tilda_feed(
            "http://8.8.8.8/api/getproductslist/?recid=2",
            dest_path=tmp_path / "f.json",
            max_mb=10,
            timeout_s=5,
            client=client,
        )

    assert seen == [None]


async def test_stops_on_short_slice_even_if_total_lies(tmp_path):
    calls: list[int] = []
    # total обещает 100 товаров, но второй срез неполный — дальше не идём
    pages = {1: [_product(1), _product(2)], 2: [_product(3)]}
    dest = tmp_path / "feed.json"

    async with _client(_slices_handler(pages, total=100, calls=calls)) as client:
        await fetch_tilda_feed(_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)

    assert calls == [1, 2]
    assert len(json.loads(dest.read_text(encoding="utf-8"))["products"]) == 3


async def test_deduplicates_products_across_slices(tmp_path):
    calls: list[int] = []
    # каталог сдвинулся между запросами — товар 2 приехал дважды
    pages = {1: [_product(1), _product(2)], 2: [_product(2), _product(3)], 3: []}
    dest = tmp_path / "feed.json"

    async with _client(_slices_handler(pages, total=9, calls=calls)) as client:
        await fetch_tilda_feed(_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)

    uids = [p["uid"] for p in json.loads(dest.read_text(encoding="utf-8"))["products"]]
    assert uids == [1, 2, 3]


async def test_hash_is_stable_against_product_order(tmp_path):
    """Порядок товаров у Tilda не гарантирован, а нестабильный хэш означал бы
    полный переимпорт каталога на каждом тике вместо skipped_unchanged."""
    hashes = []
    for pages in (
        {1: [_product(1), _product(2)]},
        {1: [_product(2), _product(1)]},
    ):
        dest = tmp_path / f"feed{len(hashes)}.json"
        async with _client(_slices_handler(pages, total=2, calls=[])) as client:
            result = await fetch_tilda_feed(
                _URL, dest_path=dest, max_mb=10, timeout_s=5, client=client
            )
        hashes.append(result.sha256)

    assert hashes[0] == hashes[1]


async def test_plain_text_error_is_permanent_failure(tmp_path):
    """Tilda отдаёт «Wrong storepartuid» телом с кодом 200."""

    def handler(request):
        return httpx.Response(200, content=b"Wrong storepartuid")

    dest = tmp_path / "feed.json"
    async with _client(handler) as client:
        with pytest.raises(FeedFetchFailed) as exc:
            await fetch_tilda_feed(_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)

    assert "Wrong storepartuid" in str(exc.value)
    assert not dest.exists()


async def test_empty_catalog_is_failure(tmp_path):
    def handler(request):
        return httpx.Response(200, json={"total": 0, "products": []})

    dest = tmp_path / "feed.json"
    async with _client(handler) as client:
        with pytest.raises(FeedFetchFailed):
            await fetch_tilda_feed(_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)


async def test_server_error_is_retriable(tmp_path):
    def handler(request):
        return httpx.Response(503)

    dest = tmp_path / "feed.json"
    async with _client(handler) as client:
        with pytest.raises(FeedFetchRetriable):
            await fetch_tilda_feed(_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)


async def test_oversize_catalog_is_rejected(tmp_path):
    big = {"uid": 1, "title": "x" * 300_000, "price": "1"}

    def handler(request):
        return httpx.Response(200, json={"total": 999, "products": [big, big]})

    dest = tmp_path / "feed.json"
    async with _client(handler) as client:
        with pytest.raises(FeedTooLarge):
            await fetch_tilda_feed(_URL, dest_path=dest, max_mb=0, timeout_s=5, client=client)


async def test_ssrf_guard_blocks_private_host(tmp_path):
    dest = tmp_path / "feed.json"
    with pytest.raises(FeedBlocked):
        await fetch_tilda_feed(
            "http://127.0.0.1/api/getproductslist/?storepartuid=1&recid=2",
            dest_path=dest,
            max_mb=10,
            timeout_s=5,
        )
