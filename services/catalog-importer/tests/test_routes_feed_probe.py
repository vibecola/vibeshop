"""Ручка пробы и сохранение ссылки незнакомого формата (NEC-545).

Проба — единственная ручка раздела, которая ничего не пишет, и это её главное
свойство: экран зовёт её до создания источника, а значит имеет право звать
сколько угодно раз.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from catalog_importer.api.app import create_app
from catalog_importer.services import intake


def _app(monkeypatch):
    app = create_app()
    app.state.db_pool = SimpleNamespace()
    app.state.redis = SimpleNamespace()
    app.state.api_client = SimpleNamespace()
    monkeypatch.setattr(
        "catalog_importer.api.routes.imports.get_settings",
        lambda: SimpleNamespace(
            upload_dir="var/imports-test",
            max_upload_mb=50,
            import_stream_name="catalog_import:imports",
            image_stream_name="catalog_import:images",
            feed_fetch_timeout_s=120,
        ),
    )
    return app


def _answer(**over) -> dict:
    base = {
        "url": "https://supplier.test/feed.yml",
        "reason": None,
        "format": "yml",
        "format_label": "YML — выгрузка для Яндекс.Маркета",
        "importer_slug": "yml",
        "products": 202,
        "with_price": 202,
        "with_sku": 202,
        "skipped": 21,
        "without_price": 21,
        "without_sku": 0,
        "samples": [{"sku": "A-1", "name": "Стул", "price": "500"}],
        "head": None,
        "message": None,
    }
    return {**base, **over}


def test_probe_route_answers_with_numbers(monkeypatch) -> None:
    monkeypatch.setattr(intake, "probe_feed_url", AsyncMock(return_value=_answer()))
    client = TestClient(_app(monkeypatch))

    response = client.post(
        "/import/companies/42/feeds/probe",
        json={"url": "https://supplier.test/feed.yml"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["products"] == 202
    assert body["samples"][0]["name"] == "Стул"


def test_probe_route_keeps_nulls_as_nulls(monkeypatch) -> None:
    """Ноль на месте «не считали» отправил бы компанию искать пропажу."""
    monkeypatch.setattr(
        intake,
        "probe_feed_url",
        AsyncMock(
            return_value=_answer(
                reason="not_a_feed",
                format="html",
                format_label="страница сайта",
                importer_slug=None,
                products=None,
                with_price=None,
                with_sku=None,
                skipped=None,
                without_price=None,
                without_sku=None,
                samples=[],
                head="<!DOCTYPE html>",
            )
        ),
    )
    client = TestClient(_app(monkeypatch))

    body = client.post(
        "/import/companies/42/feeds/probe", json={"url": "https://shop.test/"}
    ).json()

    assert body["products"] is None
    assert body["reason"] == "not_a_feed"


def test_probe_route_refuses_an_empty_link(monkeypatch) -> None:
    client = TestClient(_app(monkeypatch))

    response = client.post("/import/companies/42/feeds/probe", json={"url": ""})

    assert response.status_code == 422


def test_probe_route_passes_a_company_refusal_through(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "probe_feed_url",
        AsyncMock(side_effect=intake.CompanyDenied("нет доступа")),
    )
    client = TestClient(_app(monkeypatch))

    response = client.post(
        "/import/companies/42/feeds/probe", json={"url": "https://supplier.test/f.yml"}
    )

    assert response.status_code == 403
