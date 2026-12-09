import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
from fastapi.testclient import TestClient

from catalog_importer.api.app import create_app
from catalog_importer.services import category_mappings, intake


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


def _feed_payload(feed_id: uuid.UUID | None = None) -> dict:
    fid = feed_id or uuid.uuid4()
    return {
        "id": str(fid),
        "company_id": 42,
        "url": "https://supplier.test/feed.yml",
        "importer_slug": "yml",
        "interval_hours": 6,
        "enabled": True,
        "delete_missing": True,
        "last_sync_at": None,
        "next_sync_at": "2026-04-24T00:00:00Z",
        "last_sync_status": None,
        "last_sync_error": None,
        "last_job_id": None,
        "created_at": "2026-04-24T00:00:00Z",
        "updated_at": "2026-04-24T00:00:00Z",
    }


def _status_payload(job_id: uuid.UUID | None = None) -> dict:
    return {
        "job_id": str(job_id or uuid.uuid4()),
        "company_id": 42,
        "phase": "apply",
        "status": "running",
        "step": None,
        "importer_slug": "xlsx",
        "progress": 50,
        "queue_position": None,
        "stats": None,
        "image_tasks": None,
        "error_text": None,
        "source_filename": "catalog.xlsx",
        "delete_missing": True,
        "validate_job_id": None,
        "apply_job_id": None,
        "created_at": "2026-04-24T00:00:00Z",
        "started_at": None,
        "finished_at": None,
        "archived_at": None,
    }


def test_validate_route_returns_202(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "start_validate",
        AsyncMock(
            return_value={
                "job_id": str(uuid.uuid4()),
                "phase": "validate",
                "status": "queued",
                "importer_slug": "xlsx",
                "queue_position": 1,
                "validate_job_id": None,
            }
        ),
    )

    client = TestClient(_app(monkeypatch))
    response = client.post(
        "/import/validate",
        data={"company_id": "42"},
        files={"file": ("catalog.xlsx", b"PK\x03\x04", "application/octet-stream")},
    )

    assert response.status_code == 202
    assert response.json()["phase"] == "validate"


def test_validate_route_maps_unsupported_file_to_400(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "start_validate",
        AsyncMock(side_effect=intake.BadFile("only .xlsx files are allowed")),
    )

    client = TestClient(_app(monkeypatch))
    response = client.post(
        "/import/validate",
        data={"company_id": "42"},
        files={"file": ("catalog.csv", b"sku,name\n1,A", "text/csv")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "only .xlsx files are allowed"


def test_apply_route_rejects_job_id_and_file(monkeypatch) -> None:
    client = TestClient(_app(monkeypatch))

    response = client.post(
        "/import/apply",
        data={"company_id": "42", "job_id": str(uuid.uuid4())},
        files={"file": ("catalog.xlsx", b"PK\x03\x04", "application/octet-stream")},
    )

    assert response.status_code == 400


def test_apply_by_job_route_does_not_require_company_id(monkeypatch) -> None:
    job_id = uuid.uuid4()
    start_apply = AsyncMock(
        return_value={
            "job_id": str(uuid.uuid4()),
            "phase": "apply",
            "status": "queued",
            "importer_slug": "xlsx",
            "queue_position": 1,
            "validate_job_id": str(job_id),
        }
    )
    monkeypatch.setattr(intake, "start_apply_by_job", start_apply)
    client = TestClient(_app(monkeypatch))

    response = client.post("/import/apply", data={"job_id": str(job_id)})

    assert response.status_code == 202
    assert response.json()["validate_job_id"] == str(job_id)
    assert "company_id" not in start_apply.await_args.kwargs


def test_apply_by_file_route_requires_company_id(monkeypatch) -> None:
    client = TestClient(_app(monkeypatch))

    response = client.post(
        "/import/apply",
        files={"file": ("catalog.xlsx", b"PK\x03\x04", "application/octet-stream")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "apply requires a validated job_id"


def test_apply_by_file_route_is_disabled_even_with_company_id(monkeypatch) -> None:
    client = TestClient(_app(monkeypatch))

    response = client.post(
        "/import/apply",
        data={"company_id": "42"},
        files={"file": ("catalog.xlsx", b"PK\x03\x04", "application/octet-stream")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "apply requires a validated job_id"


def test_status_route_maps_missing_job_to_404(monkeypatch) -> None:
    monkeypatch.setattr(intake, "get_status", AsyncMock(return_value=None))
    client = TestClient(_app(monkeypatch))

    response = client.get(f"/import/status/{uuid.uuid4()}")

    assert response.status_code == 404


def test_active_uploads_route_returns_jobs(monkeypatch) -> None:
    list_active = AsyncMock(return_value=[_status_payload()])
    monkeypatch.setattr(intake, "list_active_uploads", list_active)
    client = TestClient(_app(monkeypatch))

    response = client.get("/import/uploads/active?company_id=42&limit=20&offset=5")

    assert response.status_code == 200
    assert response.json()[0]["status"] == "running"
    list_active.assert_awaited_once()
    assert list_active.await_args.kwargs["company_id"] == 42
    assert list_active.await_args.kwargs["limit"] == 20
    assert list_active.await_args.kwargs["offset"] == 5


def test_completed_uploads_route_returns_jobs(monkeypatch) -> None:
    payload = _status_payload()
    payload["status"] = "done"
    payload["finished_at"] = "2026-04-24T01:00:00Z"
    list_completed = AsyncMock(return_value=[payload])
    monkeypatch.setattr(intake, "list_completed_uploads", list_completed)
    client = TestClient(_app(monkeypatch))

    response = client.get("/import/uploads/completed")

    assert response.status_code == 200
    assert response.json()[0]["status"] == "done"
    list_completed.assert_awaited_once()


def test_archive_failed_upload_route_returns_job(monkeypatch) -> None:
    job_id = uuid.uuid4()
    payload = _status_payload(job_id)
    payload["status"] = "failed"
    payload["archived_at"] = "2026-04-24T02:00:00Z"
    archive = AsyncMock(return_value=payload)
    monkeypatch.setattr(intake, "archive_failed_upload", archive)
    client = TestClient(_app(monkeypatch))

    response = client.post(f"/import/uploads/{job_id}/archive")

    assert response.status_code == 200
    assert response.json()["archived_at"] == "2026-04-24T02:00:00Z"
    archive.assert_awaited_once()


def test_archive_failed_upload_route_rejects_non_failed(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "archive_failed_upload",
        AsyncMock(side_effect=intake.JobNotFailed()),
    )
    client = TestClient(_app(monkeypatch))

    response = client.post(f"/import/uploads/{uuid.uuid4()}/archive")

    assert response.status_code == 409
    assert response.json()["detail"] == "only failed jobs can be archived"


def test_delete_job_route_returns_delete_payload(monkeypatch) -> None:
    job_id = uuid.uuid4()
    monkeypatch.setattr(
        intake,
        "delete_queued_job",
        AsyncMock(
            return_value={
                "job_id": str(job_id),
                "deleted_from_db": True,
                "deleted_stream_entries": 1,
                "deleted_file": True,
            }
        ),
    )
    client = TestClient(_app(monkeypatch))

    response = client.delete(f"/import/jobs/{job_id}")

    assert response.status_code == 200
    assert response.json()["deleted_stream_entries"] == 1


def test_delete_job_route_rejects_non_queued(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "delete_queued_job",
        AsyncMock(side_effect=intake.JobNotQueued()),
    )
    client = TestClient(_app(monkeypatch))

    response = client.delete(f"/import/jobs/{uuid.uuid4()}")

    assert response.status_code == 409
    assert response.json()["detail"] == "only queued jobs can be deleted"


def test_rerun_route_returns_202(monkeypatch) -> None:
    source_job_id = uuid.uuid4()
    new_job_id = uuid.uuid4()
    rerun = AsyncMock(
        return_value={
            "job_id": str(new_job_id),
            "phase": "validate",
            "status": "queued",
            "importer_slug": "xlsx",
            "queue_position": 1,
            "validate_job_id": None,
        }
    )
    monkeypatch.setattr(intake, "rerun_job", rerun)
    client = TestClient(_app(monkeypatch))

    response = client.post(f"/import/jobs/{source_job_id}/rerun")

    assert response.status_code == 202
    body = response.json()
    assert body["phase"] == "validate"
    assert body["job_id"] == str(new_job_id)
    rerun.assert_awaited_once()
    assert str(rerun.await_args.args[1]) == str(source_job_id)


def test_rerun_route_maps_missing_job_to_404(monkeypatch) -> None:
    monkeypatch.setattr(intake, "rerun_job", AsyncMock(side_effect=intake.JobNotFound()))
    client = TestClient(_app(monkeypatch))

    response = client.post(f"/import/jobs/{uuid.uuid4()}/rerun")

    assert response.status_code == 404
    assert response.json()["detail"] == "job not found"


def test_rerun_route_maps_expired_file_to_410(monkeypatch) -> None:
    monkeypatch.setattr(intake, "rerun_job", AsyncMock(side_effect=intake.FileExpired()))
    client = TestClient(_app(monkeypatch))

    response = client.post(f"/import/jobs/{uuid.uuid4()}/rerun")

    assert response.status_code == 410
    assert response.json()["detail"] == "file expired"


def test_rerun_route_rejects_feed_job(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "rerun_job",
        AsyncMock(side_effect=intake.RerunNotAllowed("feed imports re-sync via the scheduler")),
    )
    client = TestClient(_app(monkeypatch))

    response = client.post(f"/import/jobs/{uuid.uuid4()}/rerun")

    assert response.status_code == 409
    assert response.json()["detail"] == "feed imports re-sync via the scheduler"


def test_status_response_includes_step_field(monkeypatch) -> None:
    job_id = uuid.uuid4()
    payload = _status_payload(job_id)
    payload["step"] = None
    monkeypatch.setattr(intake, "get_status", AsyncMock(return_value=payload))
    client = TestClient(_app(monkeypatch))

    response = client.get(f"/import/status/{job_id}")

    assert response.status_code == 200
    body = response.json()
    assert "step" in body
    assert body["step"] is None


def test_status_response_includes_image_task_progress(monkeypatch) -> None:
    job_id = uuid.uuid4()
    payload = _status_payload(job_id)
    payload["status"] = "downloading_images"
    payload["image_tasks"] = {
        "total": 10,
        "uploaded": 7,
        "remaining": 2,
        "pending": 1,
        "running": 1,
        "failed": 1,
        "cancelled": 0,
    }
    monkeypatch.setattr(intake, "get_status", AsyncMock(return_value=payload))
    client = TestClient(_app(monkeypatch))

    response = client.get(f"/import/status/{job_id}")

    assert response.status_code == 200
    assert response.json()["image_tasks"] == {
        "total": 10,
        "uploaded": 7,
        "remaining": 2,
        "pending": 1,
        "running": 1,
        "failed": 1,
        "cancelled": 0,
    }


def _formats(*slugs: str) -> list[dict]:
    """Форматы в том виде, в каком их отдаёт `intake` (NEC-544)."""
    return [
        {
            "slug": slug,
            "extensions": [".xlsx"],
            "upload_extensions": [".xlsx"],
            "is_default": slug == "xlsx",
        }
        for slug in slugs
    ]


def test_company_importers_route_returns_importers(monkeypatch) -> None:
    list_importers = AsyncMock(
        return_value={
            "company_id": 42,
            "importers": _formats("xlsx", "lighttech"),
        }
    )
    monkeypatch.setattr(intake, "list_company_importers", list_importers)
    client = TestClient(_app(monkeypatch))

    response = client.get("/import/companies/42/importers")

    assert response.status_code == 200
    assert [item["slug"] for item in response.json()["importers"]] == [
        "xlsx",
        "lighttech",
    ]
    list_importers.assert_awaited_once()


def test_set_company_custom_importer_route_returns_importers(monkeypatch) -> None:
    set_importer = AsyncMock(
        return_value={
            "company_id": 42,
            "importers": _formats("xlsx", "lighttech"),
        }
    )
    monkeypatch.setattr(intake, "set_company_custom_importer", set_importer)
    client = TestClient(_app(monkeypatch))

    response = client.put(
        "/import/admin/companies/42/custom-importer",
        json={"importer_slug": "lighttech"},
    )

    assert response.status_code == 200
    assert [item["slug"] for item in response.json()["importers"]] == [
        "xlsx",
        "lighttech",
    ]
    assert set_importer.await_args.kwargs == {
        "company_id": 42,
        "importer_slug": "lighttech",
    }


def test_set_company_custom_importer_route_rejects_unknown(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "set_company_custom_importer",
        AsyncMock(side_effect=intake.ImporterNotFound("importer not found: missing")),
    )
    client = TestClient(_app(monkeypatch))

    response = client.put(
        "/import/admin/companies/42/custom-importer",
        json={"importer_slug": "missing"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "importer not found: missing"


def test_set_company_custom_importer_route_rejects_default(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "set_company_custom_importer",
        AsyncMock(
            side_effect=intake.DefaultImporterNotCustom(
                "default importer cannot be assigned as custom"
            )
        ),
    )
    client = TestClient(_app(monkeypatch))

    response = client.put(
        "/import/admin/companies/42/custom-importer",
        json={"importer_slug": "xlsx"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "default importer cannot be assigned as custom"


def test_delete_company_custom_importer_route_returns_default(monkeypatch) -> None:
    delete_importer = AsyncMock(
        return_value={
            "company_id": 42,
            "importers": _formats("xlsx"),
        }
    )
    monkeypatch.setattr(intake, "delete_company_custom_importer", delete_importer)
    client = TestClient(_app(monkeypatch))

    response = client.delete("/import/admin/companies/42/custom-importer")

    assert response.status_code == 200
    assert response.json()["company_id"] == 42
    assert [item["slug"] for item in response.json()["importers"]] == ["xlsx"]
    delete_importer.assert_awaited_once()


def test_grant_company_importer_access_route(monkeypatch) -> None:
    grant = AsyncMock(
        return_value={
            "company_id": 42,
            "importers": _formats("xlsx", "apphome_commerceml"),
        }
    )
    monkeypatch.setattr(intake, "grant_company_importer_access", grant)
    client = TestClient(_app(monkeypatch))

    response = client.put(
        "/import/admin/companies/42/importers/apphome_commerceml/access"
    )

    assert response.status_code == 200
    assert [item["slug"] for item in response.json()["importers"]] == [
        "xlsx",
        "apphome_commerceml",
    ]
    assert grant.await_args.kwargs == {
        "company_id": 42,
        "importer_slug": "apphome_commerceml",
    }


def test_cancel_images_route_returns_cancel_payload(monkeypatch) -> None:
    job_id = uuid.uuid4()
    cancel = AsyncMock(
        return_value={
            "job_id": str(job_id),
            "status": "images_cancelled",
            "cancelled": 5,
            "deleted_stream_entries": 5,
            "image_tasks": {
                "total": 10,
                "uploaded": 3,
                "remaining": 0,
                "pending": 0,
                "running": 0,
                "failed": 2,
                "cancelled": 5,
            },
        }
    )
    monkeypatch.setattr(intake, "cancel_job_images", cancel)
    client = TestClient(_app(monkeypatch))

    response = client.post(f"/import/jobs/{job_id}/cancel-images")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "images_cancelled"
    assert body["image_tasks"]["cancelled"] == 5
    cancel.assert_awaited_once()


def test_cancel_images_route_rejects_invalid_job_state(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "cancel_job_images",
        AsyncMock(side_effect=intake.ImageCancelNotAllowed("not downloading images")),
    )
    client = TestClient(_app(monkeypatch))

    response = client.post(f"/import/jobs/{uuid.uuid4()}/cancel-images")

    assert response.status_code == 409
    assert response.json()["detail"] == "not downloading images"


def test_list_feeds_route(monkeypatch) -> None:
    monkeypatch.setattr(intake, "list_feed_sources", AsyncMock(return_value=[_feed_payload()]))
    client = TestClient(_app(monkeypatch))
    response = client.get("/import/companies/42/feeds")
    assert response.status_code == 200
    body = response.json()
    assert body["company_id"] == 42
    assert len(body["feeds"]) == 1


def test_create_feed_route(monkeypatch) -> None:
    monkeypatch.setattr(intake, "create_feed_source", AsyncMock(return_value=_feed_payload()))
    client = TestClient(_app(monkeypatch))
    response = client.post(
        "/import/companies/42/feeds",
        json={"url": "https://supplier.test/feed.yml", "interval_hours": 6},
    )
    assert response.status_code == 201
    assert response.json()["importer_slug"] == "yml"


def test_create_feed_route_rejects_zero_interval(monkeypatch) -> None:
    client = TestClient(_app(monkeypatch))
    response = client.post(
        "/import/companies/42/feeds",
        json={"url": "https://supplier.test/feed.yml", "interval_hours": 0},
    )
    assert response.status_code == 422


def test_patch_feed_route(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "update_feed_source",
        AsyncMock(return_value=_feed_payload()),
    )
    client = TestClient(_app(monkeypatch))
    response = client.patch(f"/import/feeds/{uuid.uuid4()}", json={"interval_hours": 12})
    assert response.status_code == 200


def test_patch_feed_route_not_found(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "update_feed_source",
        AsyncMock(side_effect=intake.FeedSourceNotFound()),
    )
    client = TestClient(_app(monkeypatch))
    response = client.patch(f"/import/feeds/{uuid.uuid4()}", json={"enabled": False})
    assert response.status_code == 404


def test_delete_feed_route(monkeypatch) -> None:
    monkeypatch.setattr(intake, "delete_feed_source", AsyncMock())
    client = TestClient(_app(monkeypatch))
    response = client.delete(f"/import/feeds/{uuid.uuid4()}")
    assert response.status_code == 204


def test_sync_feed_route(monkeypatch) -> None:
    monkeypatch.setattr(intake, "sync_feed_now", AsyncMock(return_value=_feed_payload()))
    client = TestClient(_app(monkeypatch))
    response = client.post(f"/import/feeds/{uuid.uuid4()}/sync")
    assert response.status_code == 200


# --- Маршруты маппинга категорий (реальная БД) -----------------------------


def _db_client(monkeypatch, pool):
    """httpx.AsyncClient поверх приложения с настоящим pg-пулом и no-op проверкой
    доступа — для роут-тестов, которые сеют/проверяют строки через сервис."""
    app = create_app()
    app.state.db_pool = pool
    app.state.redis = SimpleNamespace()
    app.state.api_client = AsyncMock()  # check_company_access — no-op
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
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    )


async def _cleanup_mappings(pool, *company_ids):
    for company_id in company_ids:
        await pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )


async def test_list_category_mappings_route(monkeypatch, pg_pool, fresh_company_id) -> None:
    try:
        await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="Мебель > Диваны",
            source_path_norm="мебель > диваны",
            target_category_id=7,
        )
        async with _db_client(monkeypatch, pg_pool) as client:
            response = await client.get(f"/import/companies/{fresh_company_id}/category-mappings")
        assert response.status_code == 200
        body = response.json()
        assert body["company_id"] == fresh_company_id
        assert len(body["mappings"]) == 1
        assert body["mappings"][0]["target_category_id"] == 7
        assert body["mappings"][0]["source_path_norm"] == "мебель > диваны"
    finally:
        await _cleanup_mappings(pg_pool, fresh_company_id)


async def test_list_category_mappings_route_unmapped_filter(
    monkeypatch, pg_pool, fresh_company_id
) -> None:
    from datetime import UTC, datetime

    try:
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("pending > one", "Pending > One")],
            seen_at=datetime.now(UTC),
        )
        await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="Mapped > Two",
            source_path_norm="mapped > two",
            target_category_id=9,
        )
        async with _db_client(monkeypatch, pg_pool) as client:
            response = await client.get(
                f"/import/companies/{fresh_company_id}/category-mappings",
                params={"unmapped": "true"},
            )
        assert response.status_code == 200
        norms = [m["source_path_norm"] for m in response.json()["mappings"]]
        assert norms == ["pending > one"]
    finally:
        await _cleanup_mappings(pg_pool, fresh_company_id)


async def test_upsert_category_mapping_route(monkeypatch, pg_pool, fresh_company_id) -> None:
    try:
        async with _db_client(monkeypatch, pg_pool) as client:
            response = await client.post(
                f"/import/companies/{fresh_company_id}/category-mappings",
                json={"source_path": "Мебель >  Угловые Диваны ", "target_category_id": 55},
            )
        assert response.status_code == 200
        body = response.json()
        # norm вычислен из source_path (схлопнут пробел, lower).
        assert body["source_path_norm"] == "мебель > угловые диваны"
        assert body["source_path_raw"] == "Мебель >  Угловые Диваны "
        assert body["target_category_id"] == 55
        # Строка реально записана — проверяем через сервис.
        targets = await category_mappings.lookup_targets(
            pg_pool, fresh_company_id, ["мебель > угловые диваны"]
        )
        assert targets == {"мебель > угловые диваны": 55}
    finally:
        await _cleanup_mappings(pg_pool, fresh_company_id)


async def test_upsert_category_mapping_route_blank_source_path(
    monkeypatch, pg_pool, fresh_company_id
) -> None:
    try:
        async with _db_client(monkeypatch, pg_pool) as client:
            response = await client.post(
                f"/import/companies/{fresh_company_id}/category-mappings",
                json={"source_path": "", "target_category_id": 1},
            )
        assert response.status_code == 422
    finally:
        await _cleanup_mappings(pg_pool, fresh_company_id)


async def test_delete_category_mapping_route(monkeypatch, pg_pool, fresh_company_id) -> None:
    try:
        row = await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="A",
            source_path_norm="a",
            target_category_id=1,
        )
        async with _db_client(monkeypatch, pg_pool) as client:
            response = await client.delete(
                f"/import/companies/{fresh_company_id}/category-mappings/{row['id']}"
            )
        assert response.status_code == 200
        assert response.json()["source_path_norm"] == "a"
        remaining = await category_mappings.list_mappings(
            pg_pool, fresh_company_id, limit=10, offset=0
        )
        assert remaining == []
    finally:
        await _cleanup_mappings(pg_pool, fresh_company_id)


async def test_batch_category_mapping_route(monkeypatch, pg_pool, fresh_company_id) -> None:
    try:
        async with _db_client(monkeypatch, pg_pool) as client:
            response = await client.post(
                f"/import/companies/{fresh_company_id}/category-mappings/batch",
                json={"source_paths": ["Паркет", "Доска > Дуб"], "target_category_id": None},
            )
        assert response.status_code == 200
        norms = sorted(m["source_path_norm"] for m in response.json()["mappings"])
        assert norms == ["доска > дуб", "паркет"]
    finally:
        await _cleanup_mappings(pg_pool, fresh_company_id)


async def test_delete_category_mapping_route_other_company_404(
    monkeypatch, pg_pool, fresh_company_id
) -> None:
    other_company = fresh_company_id + 1
    try:
        row = await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="A",
            source_path_norm="a",
            target_category_id=1,
        )
        async with _db_client(monkeypatch, pg_pool) as client:
            response = await client.delete(
                f"/import/companies/{other_company}/category-mappings/{row['id']}"
            )
        assert response.status_code == 404
        # Чужой id не удалил строку владельца.
        still = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        assert len(still) == 1
    finally:
        await _cleanup_mappings(pg_pool, fresh_company_id, other_company)


async def test_retarget_category_mappings_route(monkeypatch, pg_pool, fresh_company_id) -> None:
    try:
        await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="A",
            source_path_norm="a",
            target_category_id=5,
        )
        async with _db_client(monkeypatch, pg_pool) as client:
            response = await client.post(
                "/import/category-mappings/retarget",
                json={"from_category_id": 5, "to_category_id": 8},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["retargeted"] == 1
        # Ответ называет строки поимённо: по их id откат слияния вернёт папки.
        assert len(body["mapping_ids"]) == 1
        targets = await category_mappings.lookup_targets(pg_pool, fresh_company_id, ["a"])
        assert targets == {"a": 8}

        # Обратный вызов со списком: папка возвращается на прежнюю категорию.
        async with _db_client(monkeypatch, pg_pool) as client:
            back = await client.post(
                "/import/category-mappings/retarget-back",
                json={
                    "from_category_id": 8,
                    "to_category_id": 5,
                    "mapping_ids": body["mapping_ids"],
                },
            )
        assert back.status_code == 200
        assert back.json()["retargeted"] == 1
        assert await category_mappings.lookup_targets(pg_pool, fresh_company_id, ["a"]) == {"a": 5}
    finally:
        await _cleanup_mappings(pg_pool, fresh_company_id)


# --- Маршруты маппинга категорий (мокнутый intake, HTTP-контракт без БД) ----


def _mapping_payload(mapping_id: int = 1) -> dict:
    return {
        "id": mapping_id,
        "source_path_raw": "Мебель > Диваны",
        "source_path_norm": "мебель > диваны",
        "target_category_id": 7,
        "last_seen_at": "2026-04-24T00:00:00Z",
    }


def test_list_category_mappings_route_mocked(monkeypatch) -> None:
    list_mappings = AsyncMock(return_value=[_mapping_payload()])
    monkeypatch.setattr(intake, "list_category_mappings", list_mappings)
    client = TestClient(_app(monkeypatch))

    response = client.get(
        "/import/companies/42/category-mappings",
        params={"unmapped": "true", "limit": 20, "offset": 5},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["company_id"] == 42
    assert len(body["mappings"]) == 1
    assert body["mappings"][0]["source_path_norm"] == "мебель > диваны"
    assert body["mappings"][0]["target_category_id"] == 7
    kwargs = list_mappings.await_args.kwargs
    assert kwargs["unmapped"] is True
    assert kwargs["limit"] == 20
    assert kwargs["offset"] == 5


def test_upsert_category_mapping_route_mocked(monkeypatch) -> None:
    upsert = AsyncMock(return_value=_mapping_payload())
    monkeypatch.setattr(intake, "upsert_category_mapping", upsert)
    client = TestClient(_app(monkeypatch))

    response = client.post(
        "/import/companies/42/category-mappings",
        json={"source_path": "Мебель > Диваны", "target_category_id": 7},
    )

    assert response.status_code == 200
    assert response.json()["target_category_id"] == 7
    assert upsert.await_args.kwargs == {
        "source_path": "Мебель > Диваны",
        "target_category_id": 7,
    }


def test_upsert_category_mapping_route_rejects_blank(monkeypatch) -> None:
    upsert = AsyncMock()
    monkeypatch.setattr(intake, "upsert_category_mapping", upsert)
    client = TestClient(_app(monkeypatch))

    for blank in ("   ", " > "):
        response = client.post(
            "/import/companies/42/category-mappings",
            json={"source_path": blank, "target_category_id": 1},
        )
        assert response.status_code == 422, blank
    # Пустой после нормализации путь до intake не доходит.
    upsert.assert_not_awaited()


def test_delete_category_mapping_route_mocked(monkeypatch) -> None:
    delete = AsyncMock(return_value=_mapping_payload())
    monkeypatch.setattr(intake, "delete_category_mapping", delete)
    client = TestClient(_app(monkeypatch))

    response = client.delete("/import/companies/42/category-mappings/5")

    assert response.status_code == 200
    assert response.json()["source_path_norm"] == "мебель > диваны"
    assert delete.await_args.args[1:] == (42, 5)


def test_delete_category_mapping_route_not_found(monkeypatch) -> None:
    monkeypatch.setattr(
        intake,
        "delete_category_mapping",
        AsyncMock(side_effect=intake.CategoryMappingNotFound()),
    )
    client = TestClient(_app(monkeypatch))

    response = client.delete("/import/companies/42/category-mappings/999")

    assert response.status_code == 404
    assert response.json()["detail"] == "category mapping not found"


def test_retarget_category_mappings_route_mocked(monkeypatch) -> None:
    retarget = AsyncMock(return_value=[11, 12, 13])
    monkeypatch.setattr(intake, "retarget_category_mappings", retarget)
    client = TestClient(_app(monkeypatch))

    response = client.post(
        "/import/category-mappings/retarget",
        json={"from_category_id": 5, "to_category_id": 8},
    )

    assert response.status_code == 200
    assert response.json() == {"retargeted": 3, "mapping_ids": [11, 12, 13]}
    assert retarget.await_args.kwargs == {
        "from_category_id": 5,
        "to_category_id": 8,
    }


def test_retarget_back_route_requires_explicit_ids(monkeypatch) -> None:
    """Обратный вызов без списка не принимается вовсе.

    Список — весь смысл этого адреса: без него откат перевёл бы на источник все
    папки, смотрящие на цель, включая те, что к слиянию отношения не имеют.
    """
    client = TestClient(_app(monkeypatch))

    response = client.post(
        "/import/category-mappings/retarget-back",
        json={"from_category_id": 8, "to_category_id": 5},
    )

    assert response.status_code == 422


def test_retarget_back_route_mocked(monkeypatch) -> None:
    retarget = AsyncMock(return_value=[11])
    monkeypatch.setattr(intake, "retarget_category_mappings", retarget)
    client = TestClient(_app(monkeypatch))

    response = client.post(
        "/import/category-mappings/retarget-back",
        json={"from_category_id": 8, "to_category_id": 5, "mapping_ids": [11, 12]},
    )

    assert response.status_code == 200
    assert response.json() == {"retargeted": 1, "mapping_ids": [11]}
    assert retarget.await_args.kwargs == {
        "from_category_id": 8,
        "to_category_id": 5,
        "mapping_ids": [11, 12],
    }


def test_validate_route_passes_the_reason_to_the_screen(monkeypatch) -> None:
    """Отказ приёмки должен доехать словами (NEC-544).

    Раньше `detail` был прибит к строке «unsupported file», и человек, залив
    текстовый прайс под официальным шаблоном, видел её вместо «формат
    «xlsx» принимает только .xlsx». Сообщение придумано сервером именно для
    экрана, и терять его по дороге нечем.
    """
    monkeypatch.setattr(
        intake,
        "start_validate",
        AsyncMock(
            side_effect=intake.BadFile("формат «mtmltd» принимает только .txt")
        ),
    )

    client = TestClient(_app(monkeypatch))
    response = client.post(
        "/import/validate",
        data={"company_id": "42"},
        files={"file": ("catalog.xlsx", b"PK", "application/octet-stream")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "формат «mtmltd» принимает только .txt"


def test_company_importers_route_carries_extensions(monkeypatch) -> None:
    """Мастер строит `accept` по расширениям, значит схема обязана их пропускать."""
    monkeypatch.setattr(
        intake,
        "list_company_importers",
        AsyncMock(
            return_value={
                "company_id": 42,
                "importers": [
                    {
                        "slug": "mtmltd",
                        "extensions": [".txt"],
                        "upload_extensions": [".txt"],
                        "is_default": False,
                    }
                ],
            }
        ),
    )
    client = TestClient(_app(monkeypatch))

    response = client.get("/import/companies/42/importers")

    assert response.status_code == 200
    assert response.json()["importers"][0]["upload_extensions"] == [".txt"]
