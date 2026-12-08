"""Номер задачи импорта доходит от ручек /internal до сервиса.

Поля необязательные: импортёр старой версии их не шлёт, и его запросы обязаны
проходить как раньше, пока его не выкатили.
"""
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import get_db_pool
from app.main import app
from app.redis import get_redis

JOB_ID = "7f1c2d3e-0000-4000-8000-000000000001"


@pytest.fixture
def client():
    pool = AsyncMock()
    app.dependency_overrides[get_db_pool] = lambda: pool
    app.dependency_overrides[get_redis] = lambda: AsyncMock()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _headers():
    return {"X-Admin-Token": settings.ADMIN_TOKEN}


PRODUCT = {"group_key": "G1", "sku": "S", "name": "Товар", "category_id": 5}


@patch("app.services.import_products.ProductImportService.apply_batch", new_callable=AsyncMock)
def test_upsert_batch_passes_the_job(apply, client):
    apply.return_value = {}
    resp = client.post(
        "/internal/import/products/upsert-batch",
        headers=_headers(),
        json={
            "company_id": 1,
            "mode": "apply",
            "products": [PRODUCT],
            "job_id": JOB_ID,
            "feed_source_id": "3ca989c3-721d-40e8-b94b-c5b228c8fb8f",
        },
    )
    assert resp.status_code == 200
    job = apply.await_args.kwargs["job"]
    assert job.job_id == UUID(JOB_ID)
    assert job.feed_source_id == UUID("3ca989c3-721d-40e8-b94b-c5b228c8fb8f")


@patch("app.services.import_products.ProductImportService.apply_batch", new_callable=AsyncMock)
def test_upsert_batch_without_job_still_works(apply, client):
    apply.return_value = {}
    resp = client.post(
        "/internal/import/products/upsert-batch",
        headers=_headers(),
        json={"company_id": 1, "mode": "apply", "products": [PRODUCT]},
    )
    assert resp.status_code == 200
    assert apply.await_args.kwargs["job"].job_id is None


@patch(
    "app.services.import_products.ProductImportService.attach_images_batch",
    new_callable=AsyncMock,
)
def test_images_batch_passes_job_and_new_product(attach, client):
    resp = client.post(
        "/internal/import/products/images-batch",
        headers=_headers(),
        json={
            "company_id": 1,
            "job_id": JOB_ID,
            "images": [
                {"product_id": 42, "image_urls": ["a"], "publish": False, "new_product": True}
            ],
        },
    )
    assert resp.status_code == 200
    images = attach.await_args.args[1]
    assert images[0]["new_product"] is True
    assert attach.await_args.kwargs["job"].job_id == UUID(JOB_ID)


@patch(
    "app.services.import_products.ProductImportService.publish_product_if_ready",
    new_callable=AsyncMock,
)
def test_publish_if_ready_passes_job_and_new_product(publish, client):
    publish.return_value = {"product_id": 42, "published": True, "reasons": []}
    resp = client.post(
        "/internal/import/products/42/publish-if-ready",
        headers=_headers(),
        json={
            "company_id": 1,
            "publish_after_upload": True,
            "job_id": JOB_ID,
            "new_product": True,
        },
    )
    assert resp.status_code == 200
    assert publish.await_args.kwargs["new_product"] is True
    assert publish.await_args.kwargs["job"].job_id == UUID(JOB_ID)


@patch("app.services.import_products.ProductImportService.finalize", new_callable=AsyncMock)
def test_finalize_passes_the_job(finalize, client):
    finalize.return_value = {"deleted_products": 0, "deleted_groups": 0, "deleted": []}
    with patch("app.routers.internal.resync_company_products"), patch(
        "app.routers.internal.resync_projects_with_company_products"
    ), patch("app.routers.internal.refresh_company_product_quality_logged"):
        resp = client.post(
            "/internal/import/products/finalize",
            headers=_headers(),
            json={
                "company_id": 1,
                "all_skus": ["S"],
                "delete_missing": True,
                "job_id": JOB_ID,
            },
        )
    assert resp.status_code == 200
    assert finalize.await_args.kwargs["job"].job_id == UUID(JOB_ID)


@patch("app.services.import_products.ProductImportService.report_job", new_callable=AsyncMock)
def test_job_report_route(report, client):
    resp = client.post(
        "/internal/import/jobs/report",
        headers=_headers(),
        json={
            "company_id": 1,
            "job_id": JOB_ID,
            "status": "done",
            "created": 3,
            "processed_existing": 2,
            "deleted": 0,
            "errors": 0,
            "pending_category": 0,
        },
    )
    assert resp.status_code == 202
    assert report.await_args.args[0].created == 3


def test_job_report_requires_the_token(client):
    resp = client.post(
        "/internal/import/jobs/report",
        json={"company_id": 1, "job_id": JOB_ID, "status": "done"},
    )
    assert resp.status_code == 403
