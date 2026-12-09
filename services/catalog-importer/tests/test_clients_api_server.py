import httpx
import pytest

from catalog_importer.clients.api_server import (
    ApiServerClient,
    ApiServerUnavailable,
    CompanyAccessDenied,
)


def _client(handler, batch_retry_backoffs=(0, 0)) -> ApiServerClient:
    return ApiServerClient(
        httpx.AsyncClient(
            base_url="http://api",
            transport=httpx.MockTransport(handler),
            headers={"X-Admin-Token": "tok"},
        ),
        batch_retry_backoffs=batch_retry_backoffs,
    )


@pytest.mark.asyncio
async def test_check_access_ok() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/internal/import/companies/42/access"
        assert request.headers["X-Admin-Token"] == "tok"
        return httpx.Response(200, json={"allowed": True})

    await _client(handler).check_company_access(42)


@pytest.mark.asyncio
async def test_check_access_403_mentions_admin_token() -> None:
    client = _client(lambda request: httpx.Response(403))

    with pytest.raises(CompanyAccessDenied, match="X-Admin-Token"):
        await client.check_company_access(42)


@pytest.mark.asyncio
async def test_check_access_404_mentions_company() -> None:
    client = _client(lambda request: httpx.Response(404))

    with pytest.raises(CompanyAccessDenied, match="company 42"):
        await client.check_company_access(42)


@pytest.mark.asyncio
async def test_check_access_5xx_retries_then_raises() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(502)

    with pytest.raises(ApiServerUnavailable):
        await _client(handler).check_company_access(42)

    assert calls["count"] == 2


# --- New batch methods ---


@pytest.mark.asyncio
async def test_upsert_products_batch_normalizes_response() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": {
                    "SKU-1": {"status": "created", "product_id": 100},
                    "SKU-2": {"status": "updated", "product_id": 101},
                }
            },
        )

    result = await _client(handler).upsert_products_batch(
        1, [{"sku": "SKU-1"}, {"sku": "SKU-2"}], mode="apply"
    )

    assert result["SKU-1"]["status"] == "created"
    assert result["SKU-2"]["product_id"] == 101


@pytest.mark.asyncio
async def test_existing_product_skus_passes_payload() -> None:
    received = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        import json

        assert request.method == "POST"
        assert request.url.path == "/internal/import/products/existing-skus"
        received.update(json.loads(request.content))
        return httpx.Response(200, json={"existing_skus": ["SKU-2"]})

    result = await _client(handler).existing_product_skus(
        42, ["SKU-1", "SKU-2"]
    )

    assert received == {"company_id": 42, "skus": ["SKU-1", "SKU-2"]}
    assert result == {"SKU-2"}


@pytest.mark.asyncio
async def test_finalize_products_passes_payload() -> None:
    received = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        import json

        received.update(json.loads(request.content))
        return httpx.Response(200, json={"deleted_products": 0})

    result = await _client(handler).finalize_products(
        42, ["SKU-1", "SKU-2"], delete_missing=True
    )

    assert received["company_id"] == 42
    assert received["all_skus"] == ["SKU-1", "SKU-2"]
    assert received["delete_missing"] is True
    assert result["deleted_products"] == 0


@pytest.mark.asyncio
async def test_attach_import_image_passes_payload() -> None:
    received = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        import json

        assert request.method == "POST"
        assert request.url.path == "/internal/import/products/images-batch"
        received.update(json.loads(request.content))
        return httpx.Response(200, json={"attached": 1})

    result = await _client(handler).attach_import_image(
        42, 100, "https://example.test/image.jpg", publish=True
    )

    assert received == {
        "company_id": 42,
        "images": [
            {
                "product_id": 100,
                "image_urls": ["https://example.test/image.jpg"],
                "publish": True,
            }
        ],
    }
    assert result["attached"] == 1


@pytest.mark.asyncio
async def test_attach_import_images_passes_full_image_list() -> None:
    received = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        import json

        assert request.method == "POST"
        assert request.url.path == "/internal/import/products/images-batch"
        received.update(json.loads(request.content))
        return httpx.Response(200, json={"attached": 2})

    result = await _client(handler).attach_import_images(
        42,
        100,
        ["/static/a.jpg", "/static/b.jpg"],
        publish=False,
    )

    assert received == {
        "company_id": 42,
        "images": [
            {
                "product_id": 100,
                "image_urls": ["/static/a.jpg", "/static/b.jpg"],
                "publish": False,
            }
        ],
    }
    assert result["attached"] == 2


@pytest.mark.asyncio
async def test_attach_import_images_passes_thumbnails() -> None:
    received = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        import json

        received.update(json.loads(request.content))
        return httpx.Response(200, json={"attached": 2})

    await _client(handler).attach_import_images(
        42,
        100,
        ["/static/a.jpg", "/static/b.jpg"],
        publish=False,
        thumbnail_urls=["/static/a_thumb512.webp", None],
    )

    assert received["images"][0]["thumbnail_urls"] == [
        "/static/a_thumb512.webp",
        None,
    ]
    # Не переданы — поля в теле нет: api-server тогда адреса поставщика не трогает.
    assert "source_urls" not in received["images"][0]


@pytest.mark.asyncio
async def test_attach_import_images_passes_supplier_urls() -> None:
    received = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        import json

        received.update(json.loads(request.content))
        return httpx.Response(200, json={"attached": 1})

    await _client(handler).attach_import_images(
        42,
        100,
        ["/static/a.jpg"],
        publish=False,
        source_urls=["https://shop/a.jpg"],
    )

    assert received["images"][0]["source_urls"] == ["https://shop/a.jpg"]


@pytest.mark.asyncio
async def test_publish_import_product_if_ready_passes_payload() -> None:
    received = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        import json

        assert request.method == "POST"
        assert request.url.path == "/internal/import/products/100/publish-if-ready"
        received.update(json.loads(request.content))
        return httpx.Response(200, json={"published": True})

    result = await _client(handler).publish_import_product_if_ready(
        42, 100, publish_after_upload=False
    )

    assert received == {
        "company_id": 42,
        "publish_after_upload": False,
    }
    assert result["published"] is True


@pytest.mark.asyncio
async def test_existing_skus_with_deletable_returns_set_and_count() -> None:
    received = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        import json

        assert request.url.path == "/internal/import/products/existing-skus"
        received.update(json.loads(request.content))
        return httpx.Response(
            200, json={"existing_skus": ["SKU-2"], "deletable_count": 4}
        )

    existing, deletable = await _client(handler).existing_skus_with_deletable(
        42, ["SKU-1", "SKU-2"]
    )

    assert received == {"company_id": 42, "skus": ["SKU-1", "SKU-2"]}
    assert existing == {"SKU-2"}
    assert deletable == 4


@pytest.mark.asyncio
async def test_existing_skus_with_deletable_defaults_count_to_zero() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"existing_skus": ["SKU-2"]})

    existing, deletable = await _client(handler).existing_skus_with_deletable(
        42, ["SKU-1", "SKU-2"]
    )

    assert existing == {"SKU-2"}
    assert deletable == 0
