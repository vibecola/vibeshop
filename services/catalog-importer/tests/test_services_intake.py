import io
import uuid
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import ANY, AsyncMock

import pytest
from asyncpg.exceptions import UniqueViolationError
from fastapi import UploadFile

from catalog_importer.clients.api_server import CompanyAccessDenied
from catalog_importer.importers.registry import list_import_parsers
from catalog_importer.importers.source_rules import SourceRuleError
from catalog_importer.services import intake


@pytest.fixture(autouse=True)
def _no_first_sync(monkeypatch):
    """Создание источника сразу просит синк. Пул здесь поддельный, и настоящий
    `request_sync_now` разобрал бы его ответ как строку базы; тест, которому
    просьба важна, подменяет её сам поверх этой."""
    monkeypatch.setattr(intake.feed_repo, "request_sync_now", AsyncMock(return_value=None))


def _deps(tmp_path: Path, *, access_ok: bool = True, custom_slug: str | None = None):
    pool = AsyncMock()
    pool.fetchval.return_value = custom_slug
    pool.fetch.return_value = []
    redis = AsyncMock()
    api_client = AsyncMock()
    if not access_ok:
        api_client.check_company_access.side_effect = CompanyAccessDenied("denied")
    return intake.Deps(
        pool=pool,
        redis=redis,
        api_client=api_client,
        upload_dir=tmp_path,
        max_upload_mb=10,
        stream_name="catalog_import:imports",
    )


def _upload(name: str = "catalog.xlsx") -> UploadFile:
    return UploadFile(
        filename=name,
        file=io.BytesIO(b"PK\x03\x04"),
        headers={
            "content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        },
    )


def _slugs(result: dict) -> list[str]:
    """Слаги форматов из ответа: сам ответ несёт ещё и расширения (NEC-544)."""
    return [item["slug"] for item in result["importers"]]


def _patch_job_repo(monkeypatch, *, job: dict | None = None) -> list[dict]:
    inserted = []

    async def insert_job(pool, **kwargs):
        inserted.append(kwargs)

    async def get_job(pool, job_id):
        if job is not None:
            return job
        row = inserted[-1]
        return {
            "id": row["job_id"],
            "company_id": row["company_id"],
            "phase": row["phase"],
            "status": "queued",
            "importer_slug": row["importer_slug"],
            "file_path": row["file_path"],
            "source_filename": row["source_filename"],
            "parent_job_id": row.get("parent_job_id"),
            "delete_missing": row.get("delete_missing", True),
            "progress": 0,
            "stats": None,
            "error_text": None,
            "created_at": datetime.now(UTC),
            "started_at": None,
            "finished_at": None,
            "archived_at": None,
        }

    monkeypatch.setattr(intake.job_repo, "insert_job", insert_job)
    monkeypatch.setattr(intake.job_repo, "get_job", get_job)
    monkeypatch.setattr(intake.job_repo, "queue_position", AsyncMock(return_value=1))
    monkeypatch.setattr(intake.job_repo, "mark_enqueue_failed", AsyncMock())
    return inserted


@pytest.mark.asyncio
async def test_validate_rejects_non_xlsx(tmp_path: Path) -> None:
    with pytest.raises(intake.BadFile):
        await intake.start_validate(
            _deps(tmp_path),
            company_id=1,
            upload=UploadFile(filename="a.csv", file=io.BytesIO(b"x")),
            requested_slug=None,
        )


@pytest.mark.asyncio
async def test_validate_accepts_txt_file_with_charset(tmp_path: Path, monkeypatch) -> None:
    """Verify that .txt files with charset parameter in content-type are accepted"""
    inserted = _patch_job_repo(monkeypatch)

    result = await intake.start_validate(
        _deps(tmp_path),
        company_id=42,
        upload=UploadFile(
            filename="products.txt",
            file=io.BytesIO(b"product1\nproduct2"),
            headers={"content-type": "text/plain; charset=utf-8"},
        ),
        # Формат назван: .txt читает текстовый прайс, а не официальный шаблон.
        requested_slug="mtmltd",
    )

    assert result["phase"] == "validate"
    assert result["status"] == "queued"
    assert inserted[0]["source_filename"] == "products.txt"
    assert next(tmp_path.glob("*.txt")).read_bytes() == b"product1\nproduct2"


@pytest.mark.asyncio
async def test_validate_denied_bubbles_up(tmp_path: Path) -> None:
    with pytest.raises(intake.CompanyDenied):
        await intake.start_validate(
            _deps(tmp_path, access_ok=False),
            company_id=1,
            upload=_upload(),
            requested_slug=None,
        )


@pytest.mark.asyncio
async def test_validate_happy_path(tmp_path: Path, monkeypatch) -> None:
    inserted = _patch_job_repo(monkeypatch)

    result = await intake.start_validate(
        _deps(tmp_path, custom_slug="lighttech"),
        company_id=42,
        upload=_upload(),
        requested_slug=None,
    )

    assert result["phase"] == "validate"
    assert result["status"] == "queued"
    assert result["importer_slug"] == "lighttech"
    assert inserted[0]["phase"] == "validate"
    assert inserted[0]["source_filename"] == "catalog.xlsx"
    assert next(tmp_path.glob("*.xlsx")).read_bytes().startswith(b"PK")


def test_list_available_importers_covers_registry() -> None:
    """Список для админского выбора — весь реестр, без изъятий.

    Проверяем сам факт совпадения с реестром, а не конкретные слаги: строчка с
    ожидаемой семёркой устарела бы в тот же день, когда добавят восьмой парсер,
    и падала бы не на ошибке, а на нормальном изменении.
    """
    payload = intake.list_available_importers()
    slugs = [item["slug"] for item in payload["importers"]]

    assert slugs == sorted(slugs)
    assert set(slugs) == {parser.slug for parser in list_import_parsers()}
    assert [item for item in payload["importers"] if item["is_default"]] == [
        item for item in payload["importers"] if item["slug"] == "xlsx"
    ]
    for item in payload["importers"]:
        assert item["extensions"], item["slug"]


@pytest.mark.asyncio
async def test_list_companies_with_importers_passes_rows_through(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Компания только с доступом обязана попасть в список.

    Это и есть причина отдельного запроса: `company_settings` о ней ничего не
    знает, а настроена она не меньше остальных.
    """
    rows = [
        {"company_id": 7, "custom_importer_slug": "mtmltd", "access_slugs": ["mtmltd"]},
        {"company_id": 9, "custom_importer_slug": None, "access_slugs": ["tilda"]},
    ]
    monkeypatch.setattr(
        intake.company_settings,
        "list_companies_with_importers",
        AsyncMock(return_value=rows),
    )

    result = await intake.list_companies_with_importers(_deps(tmp_path))

    assert result == {"companies": rows}


@pytest.mark.asyncio
async def test_list_company_importers_returns_default_only(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        intake.company_settings,
        "get_custom_importer_slug",
        AsyncMock(return_value=None),
    )

    result = await intake.list_company_importers(_deps(tmp_path), 42)

    assert result["company_id"] == 42
    assert _slugs(result) == ["xlsx"]


@pytest.mark.asyncio
async def test_list_company_importers_adds_custom_slug(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        intake.company_settings,
        "get_custom_importer_slug",
        AsyncMock(return_value="lighttech"),
    )

    result = await intake.list_company_importers(_deps(tmp_path), 42)

    assert result["company_id"] == 42
    assert _slugs(result) == ["xlsx", "lighttech"]


@pytest.mark.asyncio
async def test_set_company_custom_importer_assigns_slug(
    tmp_path: Path,
    monkeypatch,
) -> None:
    set_slug = AsyncMock()
    monkeypatch.setattr(intake.company_settings, "set_custom_importer_slug", set_slug)

    result = await intake.set_company_custom_importer(
        _deps(tmp_path),
        company_id=42,
        importer_slug=" lighttech ",
    )

    assert result["company_id"] == 42
    assert _slugs(result) == ["xlsx", "lighttech"]
    set_slug.assert_awaited_once()
    assert set_slug.await_args.kwargs == {
        "company_id": 42,
        "importer_slug": "lighttech",
    }


@pytest.mark.asyncio
async def test_grant_company_importer_access_does_not_change_file_parser(
    tmp_path: Path,
    monkeypatch,
) -> None:
    grant = AsyncMock()
    monkeypatch.setattr(intake.company_settings, "grant_importer_access", grant)
    monkeypatch.setattr(
        intake.company_settings,
        "get_custom_importer_slug",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        intake.company_settings,
        "list_importer_access",
        AsyncMock(return_value=["apphome_commerceml"]),
    )

    result = await intake.grant_company_importer_access(
        _deps(tmp_path),
        company_id=42,
        importer_slug="apphome_commerceml",
    )

    assert _slugs(result) == ["xlsx", "apphome_commerceml"]
    grant.assert_awaited_once_with(
        ANY,
        company_id=42,
        importer_slug="apphome_commerceml",
    )


@pytest.mark.asyncio
async def test_set_company_custom_importer_rejects_default(tmp_path: Path) -> None:
    with pytest.raises(intake.DefaultImporterNotCustom):
        await intake.set_company_custom_importer(
            _deps(tmp_path),
            company_id=42,
            importer_slug="xlsx",
        )


@pytest.mark.asyncio
async def test_set_company_custom_importer_rejects_unknown(tmp_path: Path) -> None:
    with pytest.raises(intake.ImporterNotFound):
        await intake.set_company_custom_importer(
            _deps(tmp_path),
            company_id=42,
            importer_slug="missing",
        )


@pytest.mark.asyncio
async def test_delete_company_custom_importer_returns_default(
    tmp_path: Path,
    monkeypatch,
) -> None:
    delete_slug = AsyncMock()
    monkeypatch.setattr(
        intake.company_settings,
        "delete_custom_importer_slug",
        delete_slug,
    )

    result = await intake.delete_company_custom_importer(_deps(tmp_path), 42)

    assert result["company_id"] == 42
    assert _slugs(result) == ["xlsx"]
    delete_slug.assert_awaited_once_with(ANY, 42)


@pytest.mark.asyncio
async def test_validate_enqueue_failure_marks_job_failed(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _patch_job_repo(monkeypatch)
    deps = _deps(tmp_path)
    deps.redis.xadd.side_effect = RuntimeError("redis down")

    with pytest.raises(intake.EnqueueFailed):
        await intake.start_validate(
            deps,
            company_id=42,
            upload=_upload(),
            requested_slug="xlsx",
        )

    intake.job_repo.mark_enqueue_failed.assert_awaited_once()


@pytest.mark.asyncio
async def test_apply_by_job_rejects_unfinished_validate(
    tmp_path: Path,
    monkeypatch,
) -> None:
    job_id = uuid.uuid4()
    monkeypatch.setattr(
        intake.job_repo,
        "get_job",
        AsyncMock(return_value={"phase": "validate", "status": "running"}),
    )

    with pytest.raises(intake.ValidateNotDone):
        await intake.start_apply_by_job(
            _deps(tmp_path),
            job_id=job_id,
            delete_missing=True,
        )


@pytest.mark.asyncio
async def test_apply_by_job_rejects_missing_file(tmp_path: Path, monkeypatch) -> None:
    job_id = uuid.uuid4()
    monkeypatch.setattr(
        intake.job_repo,
        "get_job",
        AsyncMock(
            return_value={
                "company_id": 42,
                "phase": "validate",
                "status": "awaiting_apply",
                "file_path": str(tmp_path / "missing.xlsx"),
            }
        ),
    )
    monkeypatch.setattr(intake.job_repo, "has_apply_child", AsyncMock(return_value=False))

    with pytest.raises(intake.FileExpired):
        await intake.start_apply_by_job(
            _deps(tmp_path),
            job_id=job_id,
            delete_missing=True,
        )


@pytest.mark.asyncio
async def test_apply_by_job_uses_company_id_from_validate_job(
    tmp_path: Path,
    monkeypatch,
) -> None:
    job_id = uuid.uuid4()
    file_path = tmp_path / "validate.xlsx"
    file_path.write_bytes(b"x")
    inserted = _patch_job_repo(
        monkeypatch,
        job={
            "id": job_id,
            "company_id": 77,
            "phase": "validate",
            "status": "awaiting_apply",
            "importer_slug": "xlsx",
            "file_path": str(file_path),
            "source_filename": "original-catalog.xlsx",
        },
    )
    monkeypatch.setattr(intake.job_repo, "has_apply_child", AsyncMock(return_value=False))
    deps = _deps(tmp_path)

    result = await intake.start_apply_by_job(
        deps,
        job_id=job_id,
        delete_missing=True,
    )

    deps.api_client.check_company_access.assert_awaited_once_with(77)
    assert inserted[0]["company_id"] == 77
    assert inserted[0]["source_filename"] == "original-catalog.xlsx"
    assert result["validate_job_id"] == str(job_id)


@pytest.mark.asyncio
async def test_apply_by_job_accepts_legacy_relative_file_path(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr("catalog_importer.config._PROJECT_ROOT", tmp_path)
    job_id = uuid.uuid4()
    file_path = tmp_path / "var" / "imports" / "validate.xlsx"
    file_path.parent.mkdir(parents=True)
    file_path.write_bytes(b"x")
    inserted = _patch_job_repo(
        monkeypatch,
        job={
            "id": job_id,
            "company_id": 77,
            "phase": "validate",
            "status": "awaiting_apply",
            "importer_slug": "xlsx",
            "file_path": "var/imports/validate.xlsx",
            "source_filename": "original-catalog.xlsx",
        },
    )
    monkeypatch.setattr(intake.job_repo, "has_apply_child", AsyncMock(return_value=False))

    result = await intake.start_apply_by_job(
        _deps(tmp_path),
        job_id=job_id,
        delete_missing=True,
    )

    assert inserted[0]["file_path"] == "var/imports/validate.xlsx"
    assert result["validate_job_id"] == str(job_id)


@pytest.mark.asyncio
async def test_create_feed_source_checks_access_and_creates(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    created = AsyncMock(return_value={"id": uuid.uuid4(), "url": "https://x/f.yml"})
    monkeypatch.setattr(intake.feed_repo, "create", created)

    await intake.create_feed_source(deps, company_id=11, url="https://x/f.yml", interval_hours=6)

    deps.api_client.check_company_access.assert_awaited_once_with(11)
    created.assert_awaited_once()
    assert created.await_args.kwargs["company_id"] == 11


@pytest.mark.asyncio
async def test_create_feed_source_starts_first_sync_right_away(tmp_path, monkeypatch):
    """«Добавить» сразу запускает импорт: кнопку синхронизации ищут не все."""
    deps = _deps(tmp_path)
    feed_id = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo, "create", AsyncMock(return_value={"id": feed_id, "enabled": False})
    )
    request = AsyncMock(return_value={"id": feed_id, "last_sync_status": "queued"})
    monkeypatch.setattr(intake.feed_repo, "request_sync_now", request)

    result = await intake.create_feed_source(
        deps, company_id=11, url="https://x/f.yml", interval_hours=6, enabled=False
    )

    request.assert_awaited_once_with(deps.pool, feed_id)
    # Экран получает уже `queued` и может показать, что работа пошла.
    assert result["last_sync_status"] == "queued"


_TILDA_URL = (
    "https://store.tildaapi.com/api/getproductslist/?storepartuid=752185933893&recid=2442465891"
)
_DRIVE_URL = "https://drive.google.com/drive/folders/apphome-folder?usp=drive_link"


@pytest.mark.asyncio
async def test_create_feed_source_detects_slug_from_url(tmp_path, monkeypatch):
    """Компания вводит только ссылку — парсер выбирается по домену."""
    deps = _deps(tmp_path)
    created = AsyncMock(return_value={"id": uuid.uuid4()})
    monkeypatch.setattr(intake.feed_repo, "create", created)

    await intake.create_feed_source(deps, company_id=11, url=_TILDA_URL, interval_hours=6)
    assert created.await_args.kwargs["importer_slug"] == "tilda"

    await intake.create_feed_source(
        deps, company_id=11, url="https://x/feed.yml", interval_hours=6
    )
    assert created.await_args.kwargs["importer_slug"] == "yml"


@pytest.mark.asyncio
async def test_create_drive_source_requires_company_parser_access(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    created = AsyncMock(return_value={"id": uuid.uuid4()})
    monkeypatch.setattr(intake.feed_repo, "create", created)
    monkeypatch.setattr(
        intake.company_settings,
        "get_custom_importer_slug",
        AsyncMock(return_value=None),
    )

    with pytest.raises(intake.CompanyDenied, match="AppHome CommerceML"):
        await intake.create_feed_source(
            deps,
            company_id=11,
            url=_DRIVE_URL,
            interval_hours=6,
        )
    created.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_drive_source_uses_personal_parser_and_safe_delete_mode(
    tmp_path, monkeypatch
):
    deps = _deps(tmp_path, custom_slug="apphome_commerceml")
    created = AsyncMock(return_value={"id": uuid.uuid4()})
    monkeypatch.setattr(intake.feed_repo, "create", created)

    await intake.create_feed_source(
        deps,
        company_id=11,
        url=_DRIVE_URL,
        interval_hours=6,
        delete_missing=True,
    )

    kwargs = created.await_args.kwargs
    assert kwargs["importer_slug"] == "apphome_commerceml"
    assert kwargs["delete_missing"] is False
    assert kwargs["url"] == "https://drive.google.com/drive/folders/apphome-folder"


@pytest.mark.asyncio
async def test_create_feed_source_explicit_slug_wins(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    created = AsyncMock(return_value={"id": uuid.uuid4()})
    monkeypatch.setattr(intake.feed_repo, "create", created)

    await intake.create_feed_source(
        deps,
        company_id=11,
        url="https://x/feed.xlsx",
        interval_hours=6,
        importer_slug="lighttech",
    )
    assert created.await_args.kwargs["importer_slug"] == "lighttech"


@pytest.mark.asyncio
async def test_create_feed_source_rejects_tilda_url_without_part(tmp_path, monkeypatch):
    """Без storepartuid Tilda отвечает «Wrong storepartuid» — ловим сразу, а не
    через час статусом failed."""
    deps = _deps(tmp_path)
    created = AsyncMock()
    monkeypatch.setattr(intake.feed_repo, "create", created)

    with pytest.raises(intake.BadFeedUrl):
        await intake.create_feed_source(
            deps,
            company_id=11,
            url="https://store.tildaapi.com/api/getproductslist/?recid=1",
            interval_hours=6,
        )
    created.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_feed_source_redetects_slug_on_url_change(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(return_value={"id": fid, "company_id": 3, "importer_slug": "yml"}),
    )
    upd = AsyncMock(return_value={"id": fid})
    monkeypatch.setattr(intake.feed_repo, "update", upd)

    await intake.update_feed_source(deps, fid, url=_TILDA_URL)
    assert upd.await_args.kwargs["importer_slug"] == "tilda"


@pytest.mark.asyncio
async def test_update_feed_source_rejects_unknown_rule(tmp_path, monkeypatch):
    """Сломанное правило отказывают при записи, а не на каждой синхронизации.

    Иначе опечатка в имени правила ложится в БД молча, а видно её станет только
    через час: источник начнёт падать с `rule_invalid`, и текст будет про
    разбор, а не про то, что кто-то только что нажал «Сохранить».
    """
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(return_value={"id": fid, "company_id": 3, "importer_slug": "tilda"}),
    )
    upd = AsyncMock(return_value={"id": fid})
    monkeypatch.setattr(intake.feed_repo, "update", upd)

    with pytest.raises(SourceRuleError):
        await intake.update_feed_source(deps, fid, rules={"нет_такого": {}})
    upd.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_feed_source_rechecks_rules_against_new_slug(tmp_path, monkeypatch):
    """Смена ссылки меняет парсер — правила проверяются под НОВЫЙ.

    Правила Tilda, оставшиеся у источника, который автодетект перевёл на yml,
    иначе доживают до синка и роняют его: «парсер yml не принимает правил».
    """
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(
            return_value={
                "id": fid,
                "company_id": 3,
                "importer_slug": "tilda",
                "url": _TILDA_URL,
                "rules": {"price_from_descr": {"pattern": "from_amount"}},
            }
        ),
    )
    upd = AsyncMock(return_value={"id": fid})
    monkeypatch.setattr(intake.feed_repo, "update", upd)

    with pytest.raises(SourceRuleError):
        await intake.update_feed_source(
            deps, fid, url="https://example.com/catalog.yml"
        )
    upd.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_feed_source_accepts_a_valid_rule(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(return_value={"id": fid, "company_id": 3, "importer_slug": "tilda"}),
    )
    upd = AsyncMock(return_value={"id": fid})
    monkeypatch.setattr(intake.feed_repo, "update", upd)

    await intake.update_feed_source(
        deps, fid, rules={"price_from_descr": {"pattern": "from_amount"}}
    )
    assert upd.await_args.kwargs["rules"] == {
        "price_from_descr": {"pattern": "from_amount"}
    }


@pytest.mark.asyncio
async def test_list_feed_sources(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    monkeypatch.setattr(intake.feed_repo, "list_by_company", AsyncMock(return_value=[{"id": 1}]))
    result = await intake.list_feed_sources(deps, 11)
    assert result == [{"id": 1}]


@pytest.mark.asyncio
async def test_update_feed_source_not_found(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    monkeypatch.setattr(intake.feed_repo, "get", AsyncMock(return_value=None))
    with pytest.raises(intake.FeedSourceNotFound):
        await intake.update_feed_source(deps, uuid.uuid4(), interval_hours=12)


@pytest.mark.asyncio
async def test_update_feed_source_happy(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo, "get", AsyncMock(return_value={"id": fid, "company_id": 3})
    )
    upd = AsyncMock(return_value={"id": fid, "interval_hours": 12})
    monkeypatch.setattr(intake.feed_repo, "update", upd)

    result = await intake.update_feed_source(deps, fid, interval_hours=12)
    assert result["interval_hours"] == 12
    deps.api_client.check_company_access.assert_awaited_once_with(3)


@pytest.mark.asyncio
async def test_delete_feed_source_not_found(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    monkeypatch.setattr(intake.feed_repo, "get", AsyncMock(return_value=None))
    with pytest.raises(intake.FeedSourceNotFound):
        await intake.delete_feed_source(deps, uuid.uuid4())


@pytest.mark.asyncio
async def test_sync_feed_now_has_short_cooldown(tmp_path, monkeypatch):
    """Часовой лимит снят, но короткий кулдаун от повторных кликов остался."""
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    recent = datetime.now(UTC)
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(return_value={"id": fid, "company_id": 3, "last_sync_at": recent}),
    )
    request_sync = AsyncMock()
    monkeypatch.setattr(intake.feed_repo, "request_sync_now", request_sync)

    with pytest.raises(intake.FeedSyncTooSoon):
        await intake.sync_feed_now(deps, fid)
    request_sync.assert_not_awaited()


@pytest.mark.asyncio
async def test_sync_feed_now_allowed_after_cooldown(tmp_path, monkeypatch):
    """Кулдаун — минуты, а не час: починил фид, подождал чуть-чуть, повторил."""
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    long_ago = datetime.now(UTC) - intake._MANUAL_SYNC_COOLDOWN * 2
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(return_value={"id": fid, "company_id": 3, "last_sync_at": long_ago}),
    )
    request_sync = AsyncMock(
        return_value={
            "id": fid,
            "company_id": 3,
            "last_sync_at": long_ago,
            "last_sync_status": "queued",
        }
    )
    monkeypatch.setattr(intake.feed_repo, "request_sync_now", request_sync)

    result = await intake.sync_feed_now(deps, fid)
    request_sync.assert_awaited_once_with(deps.pool, fid)
    assert result["last_sync_status"] == "queued"


@pytest.mark.asyncio
async def test_sync_drive_source_rechecks_personal_access(tmp_path, monkeypatch):
    deps = _deps(tmp_path, custom_slug=None)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(
            return_value={
                "id": fid,
                "company_id": 3,
                "last_sync_at": None,
                "importer_slug": "apphome_commerceml",
            }
        ),
    )
    request_sync = AsyncMock()
    monkeypatch.setattr(intake.feed_repo, "request_sync_now", request_sync)

    with pytest.raises(intake.CompanyDenied, match="AppHome CommerceML"):
        await intake.sync_feed_now(deps, fid)
    request_sync.assert_not_awaited()


@pytest.mark.asyncio
async def test_sync_feed_now_requests_forced_reimport_without_running_it_inline(
    tmp_path, monkeypatch
):
    """HTTP-обработчик только сохраняет запрос: скачивает фид уже планировщик."""
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(return_value={"id": fid, "company_id": 3, "last_sync_at": None}),
    )
    queued = {"id": fid, "company_id": 3, "last_sync_status": "queued"}
    request_sync = AsyncMock(return_value=queued)
    monkeypatch.setattr(intake.feed_repo, "request_sync_now", request_sync)

    result = await intake.sync_feed_now(deps, fid)
    request_sync.assert_awaited_once_with(deps.pool, fid)
    assert result is queued


@pytest.mark.asyncio
async def test_sync_feed_now_does_not_trigger_slow_tick_in_http_request(
    tmp_path, monkeypatch
):
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    source = {"id": fid, "company_id": 3, "last_sync_at": None}
    monkeypatch.setattr(intake.feed_repo, "get", AsyncMock(return_value=source))
    request_sync = AsyncMock(
        return_value={**source, "last_sync_status": "queued"}
    )
    monkeypatch.setattr(
        intake.feed_repo,
        "request_sync_now",
        request_sync,
    )

    await intake.sync_feed_now(deps, fid)
    request_sync.assert_awaited_once()


@pytest.mark.asyncio
async def test_enqueue_apply_for_validated_inherits_fields(
    tmp_path: Path,
    monkeypatch,
) -> None:
    validate_job_id = uuid.uuid4()
    feed_source_id = uuid.uuid4()
    inserted = _patch_job_repo(monkeypatch)
    deps = _deps(tmp_path)

    validate_job = {
        "id": validate_job_id,
        "company_id": 88,
        "phase": "validate",
        "status": "awaiting_apply",
        "importer_slug": "yml",
        "file_path": "var/imports/feed.yml",
        "source_filename": "feed.yml",
        "feed_source_id": feed_source_id,
    }

    result = await intake.enqueue_apply_for_validated(
        deps,
        validate_job,
        delete_missing=True,
    )

    assert inserted[0]["company_id"] == 88
    assert inserted[0]["importer_slug"] == "yml"
    assert inserted[0]["parent_job_id"] == validate_job_id
    assert inserted[0]["feed_source_id"] == feed_source_id
    assert inserted[0]["delete_missing"] is True
    assert result["validate_job_id"] == str(validate_job_id)
    deps.redis.xadd.assert_awaited()


def _rerun_source_job(file_path: Path, **overrides) -> dict:
    job = {
        "id": uuid.uuid4(),
        "company_id": 77,
        "phase": "apply",
        "status": "done",
        "importer_slug": "lighttech",
        "file_path": str(file_path),
        "source_filename": "original-catalog.xlsx",
        "delete_missing": True,
        "feed_source_id": None,
    }
    job.update(overrides)
    return job


@pytest.mark.asyncio
async def test_rerun_job_creates_validate_job(tmp_path: Path, monkeypatch) -> None:
    file_path = tmp_path / "orig.xlsx"
    file_path.write_bytes(b"x")
    source = _rerun_source_job(file_path)
    inserted = _patch_job_repo(monkeypatch, job=source)
    deps = _deps(tmp_path)

    result = await intake.rerun_job(deps, source["id"])

    assert result["phase"] == "validate"
    assert result["status"] == "queued"
    assert inserted[0]["phase"] == "validate"
    assert inserted[0]["company_id"] == 77
    assert inserted[0]["importer_slug"] == "lighttech"
    assert inserted[0]["file_path"] == str(file_path)
    assert inserted[0]["source_filename"] == "original-catalog.xlsx"
    assert inserted[0]["delete_missing"] is True
    # Новый validate — не автоприменяемый и не фид-джоба.
    assert inserted[0].get("auto_apply", False) is False
    assert inserted[0].get("feed_source_id") is None
    # Новая джоба получает новый id, а не id источника.
    assert inserted[0]["job_id"] != source["id"]
    deps.api_client.check_company_access.assert_awaited_once_with(77)
    deps.redis.xadd.assert_awaited()


@pytest.mark.asyncio
async def test_rerun_job_missing_job_raises_not_found(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(intake.job_repo, "get_job", AsyncMock(return_value=None))

    with pytest.raises(intake.JobNotFound):
        await intake.rerun_job(_deps(tmp_path), uuid.uuid4())


@pytest.mark.asyncio
async def test_rerun_job_missing_file_raises_expired(tmp_path: Path, monkeypatch) -> None:
    source = _rerun_source_job(tmp_path / "gone.xlsx")
    insert = AsyncMock()
    monkeypatch.setattr(intake.job_repo, "get_job", AsyncMock(return_value=source))
    monkeypatch.setattr(intake.job_repo, "insert_job", insert)
    deps = _deps(tmp_path)

    with pytest.raises(intake.FileExpired):
        await intake.rerun_job(deps, source["id"])

    # 410 без создания джобы и без обращения к api-server.
    insert.assert_not_awaited()
    deps.api_client.check_company_access.assert_not_awaited()


@pytest.mark.asyncio
async def test_rerun_job_rejects_feed_job(tmp_path: Path, monkeypatch) -> None:
    file_path = tmp_path / "feed.xlsx"
    file_path.write_bytes(b"x")
    source = _rerun_source_job(file_path, feed_source_id=uuid.uuid4())
    insert = AsyncMock()
    monkeypatch.setattr(intake.job_repo, "get_job", AsyncMock(return_value=source))
    monkeypatch.setattr(intake.job_repo, "insert_job", insert)
    deps = _deps(tmp_path)

    with pytest.raises(intake.RerunNotAllowed):
        await intake.rerun_job(deps, source["id"])

    insert.assert_not_awaited()


@pytest.mark.asyncio
async def test_rerun_job_rejects_in_progress_job(tmp_path: Path, monkeypatch) -> None:
    file_path = tmp_path / "running.xlsx"
    file_path.write_bytes(b"x")
    source = _rerun_source_job(file_path, status="running")
    insert = AsyncMock()
    monkeypatch.setattr(intake.job_repo, "get_job", AsyncMock(return_value=source))
    monkeypatch.setattr(intake.job_repo, "insert_job", insert)

    with pytest.raises(intake.RerunNotAllowed):
        await intake.rerun_job(_deps(tmp_path), source["id"])

    insert.assert_not_awaited()


@pytest.mark.asyncio
async def test_upsert_category_mapping_computes_norm_and_checks_access(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    set_target = AsyncMock(return_value={"id": 1, "target_category_id": 55})
    monkeypatch.setattr(intake.category_mapping_repo, "set_target", set_target)

    result = await intake.upsert_category_mapping(
        deps,
        42,
        source_path="Мебель >  Угловые Диваны ",
        target_category_id=55,
    )

    assert result == {"id": 1, "target_category_id": 55}
    deps.api_client.check_company_access.assert_awaited_once_with(42)
    assert set_target.await_args.kwargs == {
        "source_path_raw": "Мебель >  Угловые Диваны ",
        "source_path_norm": "мебель > угловые диваны",
        "target_category_id": 55,
    }
    assert set_target.await_args.args == (deps.pool, 42)


@pytest.mark.asyncio
async def test_upsert_category_mapping_denied_bubbles_up(tmp_path, monkeypatch):
    deps = _deps(tmp_path, access_ok=False)
    set_target = AsyncMock()
    monkeypatch.setattr(intake.category_mapping_repo, "set_target", set_target)

    with pytest.raises(intake.CompanyDenied):
        await intake.upsert_category_mapping(deps, 42, source_path="a", target_category_id=1)
    set_target.assert_not_awaited()


@pytest.mark.asyncio
async def test_list_category_mappings_checks_access(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    monkeypatch.setattr(
        intake.category_mapping_repo,
        "list_mappings",
        AsyncMock(return_value=[{"id": 1}]),
    )

    result = await intake.list_category_mappings(deps, 42, unmapped=True, limit=100, offset=0)

    assert result == [{"id": 1}]
    deps.api_client.check_company_access.assert_awaited_once_with(42)


@pytest.mark.asyncio
async def test_delete_category_mapping_cross_company_raises(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    # Чужой id → delete_mapping вернёт None → CategoryMappingNotFound.
    monkeypatch.setattr(
        intake.category_mapping_repo,
        "delete_mapping",
        AsyncMock(return_value=None),
    )

    with pytest.raises(intake.CategoryMappingNotFound):
        await intake.delete_category_mapping(deps, 42, 999)
    deps.api_client.check_company_access.assert_awaited_once_with(42)


@pytest.mark.asyncio
async def test_delete_category_mapping_success(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    row = {"id": 1, "source_path_norm": "a"}
    monkeypatch.setattr(
        intake.category_mapping_repo,
        "delete_mapping",
        AsyncMock(return_value=row),
    )

    result = await intake.delete_category_mapping(deps, 42, 1)
    assert result == row
    deps.api_client.check_company_access.assert_awaited_once_with(42)


@pytest.mark.asyncio
async def test_retarget_category_mappings_no_access_check(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    retarget = AsyncMock(return_value=[11, 12, 13])
    monkeypatch.setattr(intake.category_mapping_repo, "retarget", retarget)

    result = await intake.retarget_category_mappings(deps, from_category_id=5, to_category_id=8)

    assert result == [11, 12, 13]
    # Глобальная операция — company access check не выполняется.
    deps.api_client.check_company_access.assert_not_awaited()
    assert retarget.await_args.args == (deps.pool, 5, 8, None)


@pytest.mark.asyncio
async def test_retarget_category_mappings_passes_explicit_ids(tmp_path, monkeypatch):
    """Откат слияния называет строки поимённо: двигать надо ровно их."""
    deps = _deps(tmp_path)
    retarget = AsyncMock(return_value=[11])
    monkeypatch.setattr(intake.category_mapping_repo, "retarget", retarget)

    await intake.retarget_category_mappings(
        deps, from_category_id=8, to_category_id=5, mapping_ids=[11, 12]
    )

    assert retarget.await_args.args == (deps.pool, 8, 5, [11, 12])


@pytest.mark.asyncio
async def test_delete_queued_job_removes_stream_file_and_db(
    tmp_path: Path,
    monkeypatch,
) -> None:
    job_id = uuid.uuid4()
    file_path = tmp_path / "job.xlsx"
    file_path.write_bytes(b"x")
    monkeypatch.setattr(
        intake.job_repo,
        "get_job",
        AsyncMock(
            return_value={
                "id": job_id,
                "status": "queued",
                "file_path": str(file_path),
            }
        ),
    )
    monkeypatch.setattr(intake.job_repo, "file_reference_count", AsyncMock(return_value=1))
    finish_job = AsyncMock()
    monkeypatch.setattr(intake.job_repo, "finish_job", finish_job)
    monkeypatch.setattr(
        intake,
        "delete_import_entries_by_job_id",
        AsyncMock(return_value=1),
    )

    result = await intake.delete_queued_job(_deps(tmp_path), job_id)

    # Строка не удаляется физически, а помечается cancelled — остаётся в истории.
    assert result == {
        "job_id": str(job_id),
        "status": "cancelled",
        "deleted_from_db": False,
        "deleted_stream_entries": 1,
        "deleted_file": True,
    }
    assert not file_path.exists()
    assert finish_job.await_args.kwargs["status"] == "cancelled"
    assert finish_job.await_args.kwargs["stats"]["cancellation"]["stage"] == "queued"


@pytest.mark.asyncio
async def test_delete_queued_job_keeps_shared_file(tmp_path: Path, monkeypatch) -> None:
    job_id = uuid.uuid4()
    file_path = tmp_path / "shared.xlsx"
    file_path.write_bytes(b"x")
    monkeypatch.setattr(
        intake.job_repo,
        "get_job",
        AsyncMock(return_value={"status": "queued", "file_path": str(file_path)}),
    )
    monkeypatch.setattr(intake.job_repo, "file_reference_count", AsyncMock(return_value=2))
    monkeypatch.setattr(intake.job_repo, "finish_job", AsyncMock())
    monkeypatch.setattr(
        intake,
        "delete_import_entries_by_job_id",
        AsyncMock(return_value=1),
    )

    result = await intake.delete_queued_job(_deps(tmp_path), job_id)

    assert result["deleted_file"] is False
    assert result["status"] == "cancelled"
    assert file_path.exists()


@pytest.mark.asyncio
async def test_delete_queued_job_rejects_non_queued(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        intake.job_repo,
        "get_job",
        AsyncMock(return_value={"status": "running", "file_path": "x.xlsx"}),
    )

    with pytest.raises(intake.JobNotQueued):
        await intake.delete_queued_job(_deps(tmp_path), uuid.uuid4())


@pytest.mark.asyncio
async def test_status_for_validate_job_includes_apply_job_id(
    tmp_path: Path,
    monkeypatch,
) -> None:
    validate_id = uuid.uuid4()
    apply_id = uuid.uuid4()
    monkeypatch.setattr(
        intake.job_repo,
        "get_job",
        AsyncMock(
            return_value={
                "id": validate_id,
                "company_id": 42,
                "phase": "validate",
                "status": "awaiting_apply",
                "importer_slug": "xlsx",
                "progress": 100,
                "stats": None,
                "error_text": None,
                "source_filename": "catalog.xlsx",
                "delete_missing": True,
                "parent_job_id": None,
                "created_at": datetime.now(UTC),
                "started_at": None,
                "finished_at": None,
            }
        ),
    )
    monkeypatch.setattr(
        intake.job_repo,
        "find_apply_child_id",
        AsyncMock(return_value=apply_id),
    )
    monkeypatch.setattr(intake.job_repo, "queue_position", AsyncMock(return_value=None))
    monkeypatch.setattr(intake.job_repo, "image_task_progress", AsyncMock())

    result = await intake.get_status(_deps(tmp_path), validate_id)

    assert result["apply_job_id"] == str(apply_id)
    assert result["validate_job_id"] is None
    assert result["image_tasks"] is None
    assert result["delete_missing"] is None
    intake.job_repo.image_task_progress.assert_not_awaited()


@pytest.mark.asyncio
async def test_status_for_apply_job_includes_parent_and_validate_ids(
    tmp_path: Path,
    monkeypatch,
) -> None:
    validate_id = uuid.uuid4()
    apply_id = uuid.uuid4()
    monkeypatch.setattr(
        intake.job_repo,
        "get_job",
        AsyncMock(
            return_value={
                "id": apply_id,
                "company_id": 42,
                "phase": "apply",
                "status": "queued",
                "importer_slug": "xlsx",
                "progress": 0,
                "stats": None,
                "error_text": None,
                "source_filename": "catalog.xlsx",
                "delete_missing": True,
                "parent_job_id": validate_id,
                "created_at": datetime.now(UTC),
                "started_at": None,
                "finished_at": None,
            }
        ),
    )
    monkeypatch.setattr(intake.job_repo, "queue_position", AsyncMock(return_value=1))
    monkeypatch.setattr(
        intake.job_repo,
        "image_task_progress",
        AsyncMock(
            return_value={
                "total": 10,
                "uploaded": 7,
                "remaining": 2,
                "pending": 1,
                "running": 1,
                "failed": 1,
                "cancelled": 0,
            }
        ),
    )

    result = await intake.get_status(_deps(tmp_path), apply_id)

    assert result["validate_job_id"] == str(validate_id)
    assert result["apply_job_id"] is None
    assert result["delete_missing"] is True
    assert result["image_tasks"] == {
        "total": 10,
        "uploaded": 7,
        "remaining": 2,
        "pending": 1,
        "running": 1,
        "failed": 1,
        "cancelled": 0,
    }


@pytest.mark.asyncio
async def test_list_active_uploads_returns_formatted_jobs(
    tmp_path: Path,
    monkeypatch,
) -> None:
    job_id = uuid.uuid4()
    monkeypatch.setattr(
        intake.job_repo,
        "list_active_uploads",
        AsyncMock(
            return_value=[
                {
                    "id": job_id,
                    "company_id": 42,
                    "phase": "apply",
                    "status": "running",
                    "importer_slug": "xlsx",
                    "progress": 25,
                    "stats": None,
                    "error_text": None,
                    "source_filename": "catalog.xlsx",
                    "delete_missing": True,
                    "parent_job_id": None,
                    "created_at": datetime.now(UTC),
                    "started_at": None,
                    "finished_at": None,
                    "archived_at": None,
                }
            ]
        ),
    )
    monkeypatch.setattr(intake.job_repo, "queue_position", AsyncMock(return_value=None))
    monkeypatch.setattr(
        intake.job_repo,
        "image_task_progress",
        AsyncMock(
            return_value={
                "total": 0,
                "uploaded": 0,
                "remaining": 0,
                "pending": 0,
                "running": 0,
                "failed": 0,
                "cancelled": 0,
            }
        ),
    )

    result = await intake.list_active_uploads(
        _deps(tmp_path),
        company_id=42,
        limit=10,
        offset=5,
    )

    assert result[0]["job_id"] == str(job_id)
    assert result[0]["status"] == "running"
    intake.job_repo.list_active_uploads.assert_awaited_once()
    assert intake.job_repo.list_active_uploads.await_args.kwargs["company_id"] == 42
    assert intake.job_repo.list_active_uploads.await_args.kwargs["limit"] == 10
    assert intake.job_repo.list_active_uploads.await_args.kwargs["offset"] == 5


@pytest.mark.asyncio
async def test_list_completed_uploads_includes_archived_failed(
    tmp_path: Path,
    monkeypatch,
) -> None:
    job_id = uuid.uuid4()
    archived_at = datetime.now(UTC)
    monkeypatch.setattr(
        intake.job_repo,
        "list_completed_uploads",
        AsyncMock(
            return_value=[
                {
                    "id": job_id,
                    "company_id": 42,
                    "phase": "validate",
                    "status": "failed",
                    "importer_slug": "xlsx",
                    "progress": 10,
                    "stats": None,
                    "error_text": "bad file",
                    "source_filename": "catalog.xlsx",
                    "delete_missing": True,
                    "parent_job_id": None,
                    "created_at": archived_at,
                    "started_at": None,
                    "finished_at": archived_at,
                    "archived_at": archived_at,
                }
            ]
        ),
    )
    monkeypatch.setattr(intake.job_repo, "find_apply_child_id", AsyncMock(return_value=None))
    monkeypatch.setattr(intake.job_repo, "queue_position", AsyncMock(return_value=None))

    result = await intake.list_completed_uploads(
        _deps(tmp_path),
        company_id=None,
        limit=100,
        offset=0,
    )

    assert result[0]["status"] == "failed"
    assert result[0]["archived_at"] is not None


@pytest.mark.asyncio
async def test_archive_failed_upload_marks_failed_job(
    tmp_path: Path,
    monkeypatch,
) -> None:
    job_id = uuid.uuid4()
    archived_at = datetime.now(UTC)
    failed_job = {
        "id": job_id,
        "company_id": 42,
        "phase": "apply",
        "status": "failed",
        "importer_slug": "xlsx",
        "progress": 10,
        "stats": None,
        "error_text": "boom",
        "source_filename": "catalog.xlsx",
        "delete_missing": True,
        "parent_job_id": None,
        "created_at": archived_at,
        "started_at": None,
        "finished_at": archived_at,
        "archived_at": archived_at,
    }
    monkeypatch.setattr(intake.job_repo, "get_job", AsyncMock(return_value=failed_job))
    monkeypatch.setattr(
        intake.job_repo,
        "archive_failed_job",
        AsyncMock(return_value=failed_job),
    )
    monkeypatch.setattr(intake.job_repo, "queue_position", AsyncMock(return_value=None))
    monkeypatch.setattr(
        intake.job_repo,
        "image_task_progress",
        AsyncMock(
            return_value={
                "total": 0,
                "uploaded": 0,
                "remaining": 0,
                "pending": 0,
                "running": 0,
                "failed": 0,
                "cancelled": 0,
            }
        ),
    )
    deps = _deps(tmp_path)

    result = await intake.archive_failed_upload(deps, job_id)

    assert result["job_id"] == str(job_id)
    assert result["archived_at"] is not None
    intake.job_repo.archive_failed_job.assert_awaited_once_with(
        deps.pool,
        job_id,
    )


@pytest.mark.asyncio
async def test_cancel_job_images_marks_images_cancelled(
    tmp_path: Path,
    monkeypatch,
) -> None:
    job_id = uuid.uuid4()
    job = {
        "id": job_id,
        "company_id": 42,
        "phase": "apply",
        "status": "downloading_images",
        "stats": {"image_tasks": {"inserted": 10, "enqueued": 10}},
    }
    progress = {
        "total": 10,
        "uploaded": 3,
        "remaining": 0,
        "pending": 0,
        "running": 0,
        "failed": 2,
        "cancelled": 5,
    }
    monkeypatch.setattr(intake.job_repo, "get_job", AsyncMock(return_value=job))
    monkeypatch.setattr(
        intake.image_tasks,
        "cancel_unfinished_image_tasks",
        AsyncMock(return_value=5),
    )
    monkeypatch.setattr(
        intake,
        "delete_image_entries_by_job_id",
        AsyncMock(return_value=5),
    )
    monkeypatch.setattr(
        intake.job_repo,
        "image_task_progress",
        AsyncMock(return_value=progress),
    )
    monkeypatch.setattr(intake.job_repo, "finish_job_from", AsyncMock(return_value=True))
    reindex = AsyncMock()
    monkeypatch.setattr(intake.job_reindex, "reindex_job", reindex)
    deps = _deps(tmp_path)

    result = await intake.cancel_job_images(deps, job_id)

    assert result == {
        "job_id": str(job_id),
        "status": "images_cancelled",
        "cancelled": 5,
        "deleted_stream_entries": 5,
        "image_tasks": progress,
    }
    intake.image_tasks.cancel_unfinished_image_tasks.assert_awaited_once_with(
        deps.pool,
        job_id=job_id,
    )
    intake.delete_image_entries_by_job_id.assert_awaited_once_with(
        deps.redis,
        stream="catalog_import:images",
        job_id=str(job_id),
    )
    finish_kwargs = intake.job_repo.finish_job_from.await_args.kwargs
    assert finish_kwargs["expected_status"] == "downloading_images"
    assert finish_kwargs["status"] == "images_cancelled"
    assert finish_kwargs["stats"]["image_tasks"]["cancelled"] is True
    assert finish_kwargs["stats"]["image_tasks"]["cancelled_count"] == 5
    # Скачанные до отмены фото прикреплены, остальные товары остаются как есть:
    # индекс обновляется один раз, иначе импорт без finalize так и не доедет.
    reindex.assert_awaited_once_with(
        deps.pool, deps.api_client, job_id=job_id, company_id=42, feed_source_id=None
    )


def _patch_cancel(monkeypatch, job, *, transitioned):
    monkeypatch.setattr(intake.job_repo, "get_job", AsyncMock(return_value=job))
    monkeypatch.setattr(
        intake.image_tasks, "cancel_unfinished_image_tasks", AsyncMock(return_value=1)
    )
    monkeypatch.setattr(intake, "delete_image_entries_by_job_id", AsyncMock(return_value=1))
    monkeypatch.setattr(
        intake.job_repo, "image_task_progress", AsyncMock(return_value={"cancelled": 1})
    )
    monkeypatch.setattr(
        intake.job_repo, "finish_job_from", AsyncMock(return_value=transitioned)
    )
    reindex = AsyncMock()
    monkeypatch.setattr(intake.job_reindex, "reindex_job", reindex)
    return reindex


def _downloading_job(job_id):
    return {
        "id": job_id,
        "company_id": 42,
        "phase": "apply",
        "status": "downloading_images",
        "stats": {},
    }


@pytest.mark.asyncio
async def test_cancel_job_images_does_not_reindex_when_images_finished_first(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Последнее фото закрыло задачу раньше отмены — ресинк уже попросил воркер."""
    job_id = uuid.uuid4()
    reindex = _patch_cancel(monkeypatch, _downloading_job(job_id), transitioned=False)
    deps = _deps(tmp_path)

    await intake.cancel_job_images(deps, job_id)

    reindex.assert_not_awaited()


@pytest.mark.asyncio
async def test_cancel_job_images_survives_a_failed_reindex(
    tmp_path: Path,
    monkeypatch,
) -> None:
    job_id = uuid.uuid4()
    reindex = _patch_cancel(monkeypatch, _downloading_job(job_id), transitioned=True)
    reindex.side_effect = RuntimeError("api down")
    deps = _deps(tmp_path)

    result = await intake.cancel_job_images(deps, job_id)

    assert result["status"] == "images_cancelled"


@pytest.mark.asyncio
async def test_cancel_job_images_rejects_non_downloading_job(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        intake.job_repo,
        "get_job",
        AsyncMock(
            return_value={
                "id": uuid.uuid4(),
                "phase": "apply",
                "status": "done",
            }
        ),
    )

    with pytest.raises(intake.ImageCancelNotAllowed):
        await intake.cancel_job_images(_deps(tmp_path), uuid.uuid4())


@pytest.mark.asyncio
async def test_archive_failed_upload_rejects_non_failed(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        intake.job_repo,
        "get_job",
        AsyncMock(return_value={"status": "running"}),
    )

    with pytest.raises(intake.JobNotFailed):
        await intake.archive_failed_upload(_deps(tmp_path), uuid.uuid4())


@pytest.mark.asyncio
async def test_create_feed_source_stores_normalized_url(tmp_path, monkeypatch):
    """В БД уезжает канонический URL — иначе UNIQUE (company_id, url) ловит
    только побайтовые дубли, а Tilda-ссылка с кэш-бастером `c` их обходит."""
    deps = _deps(tmp_path)
    created = AsyncMock(return_value={"id": uuid.uuid4()})
    monkeypatch.setattr(intake.feed_repo, "create", created)

    await intake.create_feed_source(
        deps,
        company_id=11,
        url=_TILDA_URL + "&c=1786180912466&slice=1&size=36",
        interval_hours=6,
    )

    stored = created.await_args.kwargs["url"]
    assert "c=" not in stored
    assert "slice=" not in stored
    assert "storepartuid=752185933893" in stored


@pytest.mark.asyncio
async def test_create_feed_source_reports_duplicate_as_conflict(tmp_path, monkeypatch):
    """UNIQUE-нарушение раньше выходило наружу 500-й с текстом SQL."""
    deps = _deps(tmp_path)
    monkeypatch.setattr(
        intake.feed_repo,
        "create",
        AsyncMock(side_effect=UniqueViolationError("duplicate key")),
    )

    with pytest.raises(intake.FeedAlreadyExists):
        await intake.create_feed_source(
            deps, company_id=11, url="https://x/feed.yml", interval_hours=6
        )


@pytest.mark.asyncio
async def test_update_feed_source_normalizes_and_reports_duplicate(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(return_value={"id": fid, "company_id": 3, "importer_slug": "yml"}),
    )
    monkeypatch.setattr(
        intake.feed_repo,
        "update",
        AsyncMock(side_effect=UniqueViolationError("duplicate key")),
    )

    with pytest.raises(intake.FeedAlreadyExists):
        await intake.update_feed_source(deps, fid, url=_TILDA_URL + "&c=123")


@pytest.mark.asyncio
async def test_create_feed_source_keeps_raw_url_and_title(tmp_path, monkeypatch):
    """В карточке показываем ссылку как её ввели; url остаётся каноническим."""
    deps = _deps(tmp_path)
    created = AsyncMock(return_value={"id": uuid.uuid4()})
    monkeypatch.setattr(intake.feed_repo, "create", created)

    raw = _TILDA_URL + "&c=1786180912466"
    await intake.create_feed_source(
        deps, company_id=11, url=raw, interval_hours=6, title="  Бамбук  "
    )

    kwargs = created.await_args.kwargs
    assert kwargs["raw_url"] == raw
    assert "c=" not in kwargs["url"]
    assert kwargs["title"] == "Бамбук"


@pytest.mark.asyncio
async def test_blank_title_is_stored_as_none(tmp_path, monkeypatch):
    """Пустая строка — это «нет названия», иначе на карточке вместо ссылки
    отрисуется пустое место."""
    deps = _deps(tmp_path)
    created = AsyncMock(return_value={"id": uuid.uuid4()})
    monkeypatch.setattr(intake.feed_repo, "create", created)

    await intake.create_feed_source(
        deps, company_id=11, url="https://x/feed.yml", interval_hours=6, title="   "
    )
    assert created.await_args.kwargs["title"] is None


@pytest.mark.asyncio
async def test_update_feed_source_refreshes_raw_url(tmp_path, monkeypatch):
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(return_value={"id": fid, "company_id": 3, "importer_slug": "yml"}),
    )
    upd = AsyncMock(return_value={"id": fid})
    monkeypatch.setattr(intake.feed_repo, "update", upd)

    raw = _TILDA_URL + "&c=42"
    await intake.update_feed_source(deps, fid, url=raw, title=" Камень ")

    kwargs = upd.await_args.kwargs
    assert kwargs["raw_url"] == raw
    assert "c=" not in kwargs["url"]
    assert kwargs["title"] == "Камень"


@pytest.mark.asyncio
async def test_manual_importer_slug_survives_url_change(tmp_path, monkeypatch):
    """Фид, заведённый явно как lighttech, после правки ссылки не должен тихо
    вернуться к автодетекту и упасть на разборе."""
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(
            return_value={
                "id": fid,
                "company_id": 3,
                "importer_slug": "lighttech",
                "url": "https://supplier.test/old.xml",
            }
        ),
    )
    upd = AsyncMock(return_value={"id": fid})
    monkeypatch.setattr(intake.feed_repo, "update", upd)

    await intake.update_feed_source(deps, fid, url="https://supplier.test/new.xml")
    assert upd.await_args.kwargs["importer_slug"] == "lighttech"


@pytest.mark.asyncio
async def test_autodetected_slug_is_refreshed_on_url_change(tmp_path, monkeypatch):
    """А автодетект остаётся автодетектом: yml → tilda при смене ссылки."""
    deps = _deps(tmp_path)
    fid = uuid.uuid4()
    monkeypatch.setattr(
        intake.feed_repo,
        "get",
        AsyncMock(
            return_value={
                "id": fid,
                "company_id": 3,
                "importer_slug": "yml",
                "url": "https://supplier.test/feed.yml",
            }
        ),
    )
    upd = AsyncMock(return_value={"id": fid})
    monkeypatch.setattr(intake.feed_repo, "update", upd)

    await intake.update_feed_source(deps, fid, url=_TILDA_URL)
    assert upd.await_args.kwargs["importer_slug"] == "tilda"


# ── Файл проверяется по выбранному формату, а не по общему списку (NEC-544) ──
#
# До этого проверка знала два расширения на весь сервис и ничего не знала о
# том, чем человек собрался грузить. Текстовый прайс проходил под официальным
# шаблоном и падал позже английской строкой из parse_file, а .json от Tilda
# отвергался словами «only .xlsx and .txt», хотя дело не в файле, а в том, что
# такой формат приезжает по ссылке.


@pytest.mark.asyncio
async def test_upload_refuses_extension_the_chosen_format_cannot_read(
    tmp_path: Path,
) -> None:
    with pytest.raises(intake.BadFile) as excinfo:
        await intake.start_validate(
            _deps(tmp_path),
            company_id=1,
            upload=_upload("price.xlsx"),
            requested_slug="mtmltd",
        )

    assert ".txt" in str(excinfo.value)


@pytest.mark.asyncio
async def test_text_price_uploads_under_its_own_format(
    tmp_path: Path, monkeypatch
) -> None:
    inserted = _patch_job_repo(monkeypatch)

    result = await intake.start_validate(
        _deps(tmp_path),
        company_id=42,
        upload=UploadFile(
            filename="price.txt",
            file=io.BytesIO(b"row"),
            headers={"content-type": "text/plain"},
        ),
        requested_slug="mtmltd",
    )

    assert result["status"] == "queued"
    assert inserted[0]["importer_slug"] == "mtmltd"


@pytest.mark.asyncio
async def test_upload_says_a_feed_format_arrives_by_link(tmp_path: Path) -> None:
    with pytest.raises(intake.BadFile) as excinfo:
        await intake.start_validate(
            _deps(tmp_path),
            company_id=1,
            upload=UploadFile(
                filename="products.json",
                file=io.BytesIO(b"{}"),
                headers={"content-type": "application/json"},
            ),
            requested_slug="tilda",
        )

    assert "ссылк" in str(excinfo.value)


@pytest.mark.asyncio
async def test_upload_refuses_a_format_the_registry_no_longer_knows(
    tmp_path: Path,
) -> None:
    with pytest.raises(intake.BadFile) as excinfo:
        await intake.start_validate(
            _deps(tmp_path),
            company_id=1,
            upload=_upload(),
            requested_slug="разогнанный-парсер",
        )

    assert "разогнанный-парсер" in str(excinfo.value)


@pytest.mark.asyncio
async def test_company_formats_carry_what_each_of_them_accepts(
    tmp_path: Path, monkeypatch
) -> None:
    """Экрану загрузки нужны расширения, а не голые слаги.

    Без них мастер подставлял собственный список в `accept` у поля выбора
    файла, и .txt в нём не значился вовсе: текстовый прайс не выбирался в
    диалоге, хотя перетаскиванием проходил насквозь.
    """
    monkeypatch.setattr(
        intake.company_settings,
        "list_importer_access",
        AsyncMock(return_value=["mtmltd"]),
    )

    result = await intake.list_company_importers(_deps(tmp_path), 42)

    by_slug = {item["slug"]: item for item in result["importers"]}
    assert by_slug["xlsx"]["upload_extensions"] == [".xlsx"]
    assert by_slug["mtmltd"]["upload_extensions"] == [".txt"]
