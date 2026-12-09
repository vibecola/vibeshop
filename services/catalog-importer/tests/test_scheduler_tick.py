import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from catalog_importer.services.feed_fetcher import (
    FeedFetchFailed,
    FeedFetchRetriable,
    FetchResult,
)
from catalog_importer.workers import scheduler

pytestmark = pytest.mark.asyncio


def _deps(tmp_path) -> SimpleNamespace:
    return SimpleNamespace(
        pool=AsyncMock(),
        redis=AsyncMock(),
        stream_name="catalog_import:imports",
        upload_dir=tmp_path,
        max_upload_mb=10,
        feed_max_mb=256,
        feed_fetch_timeout_s=30,
    )


def _source(**over) -> dict:
    base = {
        "id": uuid.uuid4(),
        "company_id": 5,
        "url": "https://supplier.test/feed.yml",
        "importer_slug": "yml",
        "interval_hours": 6,
        "delete_missing": True,
        "last_feed_hash": "OLD",
    }
    base.update(over)
    return base


def _patch_repo(monkeypatch):
    insert_job = AsyncMock()
    enqueue = AsyncMock()
    mark_synced = AsyncMock(return_value={**_source(), "consecutive_failures": 1})
    mark_retry = AsyncMock(
        return_value={
            **_source(),
            "consecutive_failures": 1,
            "failing_since": datetime.now(UTC),
        }
    )
    set_next = AsyncMock()
    clear_sync_request = AsyncMock()
    mark_downloading = AsyncMock()
    monkeypatch.setattr(scheduler.feed_sources, "mark_downloading", mark_downloading)
    monkeypatch.setattr(scheduler.job_repo, "insert_job", insert_job)
    monkeypatch.setattr(scheduler, "enqueue_import", enqueue)
    monkeypatch.setattr(scheduler.feed_sources, "mark_synced", mark_synced)
    monkeypatch.setattr(scheduler.feed_sources, "mark_retry", mark_retry)
    monkeypatch.setattr(scheduler.feed_sources, "set_next_sync_at", set_next)
    monkeypatch.setattr(
        scheduler.feed_sources, "clear_sync_request", clear_sync_request
    )
    touch_pending = AsyncMock(return_value=0)
    monkeypatch.setattr(scheduler.category_mappings, "touch_company_pending", touch_pending)
    return SimpleNamespace(
        insert_job=insert_job,
        enqueue=enqueue,
        mark_synced=mark_synced,
        mark_retry=mark_retry,
        set_next=set_next,
        clear_sync_request=clear_sync_request,
        touch_pending=touch_pending,
        mark_downloading=mark_downloading,
    )


async def test_tick_skips_unchanged_hash(tmp_path, monkeypatch):
    spies = _patch_repo(monkeypatch)
    monkeypatch.setattr(
        scheduler,
        "fetch_feed",
        AsyncMock(
            return_value=FetchResult(
                path=tmp_path / "x.yml", sha256="OLD", content_type="application/xml"
            )
        ),
    )

    await scheduler.tick_feed_source(_deps(tmp_path), _source(last_feed_hash="OLD"))

    spies.insert_job.assert_not_awaited()
    spies.enqueue.assert_not_awaited()
    assert spies.mark_synced.await_args.kwargs["status"] == "skipped_unchanged"
    # Задачи нет → upsert_pending не выполнится, поэтому пути сопоставления
    # надо явно отметить живыми, иначе вычистка по порогу снесёт их у компании
    # со стабильным каталогом.
    spies.touch_pending.assert_awaited_once()


async def test_tick_creates_validate_job_on_change(tmp_path, monkeypatch):
    spies = _patch_repo(monkeypatch)
    monkeypatch.setattr(
        scheduler,
        "fetch_feed",
        AsyncMock(
            return_value=FetchResult(
                path=tmp_path / "x.yml", sha256="NEW", content_type="application/xml"
            )
        ),
    )
    source = _source(last_feed_hash="OLD")

    await scheduler.tick_feed_source(_deps(tmp_path), source)

    spies.insert_job.assert_awaited_once()
    kwargs = spies.insert_job.await_args.kwargs
    assert kwargs["phase"] == "validate"
    assert kwargs["importer_slug"] == "yml"
    assert kwargs["feed_source_id"] == source["id"]
    assert kwargs["auto_apply"] is True
    assert kwargs["delete_missing"] is True
    spies.enqueue.assert_awaited_once()
    assert spies.mark_synced.await_args.kwargs["feed_hash"] == "NEW"


async def test_manual_request_forces_import_and_is_cleared_after_enqueue(
    tmp_path, monkeypatch
):
    spies = _patch_repo(monkeypatch)
    requested_at = datetime.now(UTC)
    monkeypatch.setattr(
        scheduler,
        "fetch_feed",
        AsyncMock(
            return_value=FetchResult(
                path=tmp_path / "x.yml", sha256="SAME", content_type="application/xml"
            )
        ),
    )
    source = _source(last_feed_hash="SAME", sync_requested_at=requested_at)

    await scheduler.tick_feed_source(deps := _deps(tmp_path), source, force=True)

    spies.insert_job.assert_awaited_once()
    spies.clear_sync_request.assert_awaited_once_with(
        deps.pool, source["id"], requested_at
    )


async def test_due_manual_request_is_dispatched_as_forced(tmp_path, monkeypatch):
    requested_at = datetime.now(UTC)
    source = _source(enabled=False, sync_requested_at=requested_at)
    deps = _deps(tmp_path)
    monkeypatch.setattr(
        scheduler.feed_sources,
        "due_for_sync",
        AsyncMock(return_value=[source]),
    )
    tick = AsyncMock()
    monkeypatch.setattr(scheduler, "tick_feed_source", tick)

    await scheduler._process_due_sources(deps)

    tick.assert_awaited_once_with(deps, source, force=True)


async def test_tick_shows_downloading_before_the_fetch_starts(tmp_path, monkeypatch):
    """Скачивание — минуты, и всё это время карточка должна говорить, что идёт."""
    spies = _patch_repo(monkeypatch)
    order: list[str] = []
    spies.set_next.side_effect = lambda *a, **k: order.append("next_sync_at")
    spies.mark_downloading.side_effect = lambda *a, **k: order.append("downloading")

    async def fetch(*args, **kwargs):
        order.append("fetch")
        return FetchResult(path=tmp_path / "x.yml", sha256="NEW", content_type="application/xml")

    monkeypatch.setattr(scheduler, "fetch_feed", fetch)
    source = _source()

    await scheduler.tick_feed_source(deps := _deps(tmp_path), source)

    assert order == ["next_sync_at", "downloading", "fetch"]
    spies.mark_downloading.assert_awaited_once_with(deps.pool, source["id"])


async def test_crash_of_one_source_marks_it_failed_not_forever_running(tmp_path, monkeypatch):
    """Падение, о котором не знают штатные ветки, не оставляет «Получаем товары»."""
    spies = _patch_repo(monkeypatch)
    requested_at = datetime.now(UTC)
    broken = _source(sync_requested_at=requested_at)
    healthy = _source()
    monkeypatch.setattr(
        scheduler.feed_sources, "due_for_sync", AsyncMock(return_value=[broken, healthy])
    )
    tick = AsyncMock(side_effect=[RuntimeError("неожиданно"), None])
    monkeypatch.setattr(scheduler, "tick_feed_source", tick)
    deps = _deps(tmp_path)

    await scheduler._process_due_sources(deps)

    # Цикл не встал: второй источник обработан.
    assert tick.await_count == 2
    spies.mark_synced.assert_awaited_once()
    assert spies.mark_synced.await_args.args[1] == broken["id"]
    assert spies.mark_synced.await_args.kwargs["status"] == "failed"
    spies.clear_sync_request.assert_awaited_once_with(deps.pool, broken["id"], requested_at)


async def test_tick_routes_tilda_to_its_fetcher_and_json_file(tmp_path, monkeypatch):
    """Tilda качается постраничным фетчером, а файл сохраняется как .json —
    иначе parse_file отвергнет его по расширению."""
    spies = _patch_repo(monkeypatch)
    tilda_fetch = AsyncMock(
        return_value=FetchResult(
            path=tmp_path / "x.json", sha256="NEW", content_type="application/json"
        )
    )
    yml_fetch = AsyncMock()
    monkeypatch.setattr(scheduler, "fetch_tilda_feed", tilda_fetch)
    monkeypatch.setattr(scheduler, "fetch_feed", yml_fetch)

    source = _source(
        importer_slug="tilda",
        url="https://store.tildaapi.com/api/getproductslist/?storepartuid=1&recid=2",
    )
    await scheduler.tick_feed_source(_deps(tmp_path), source)

    tilda_fetch.assert_awaited_once()
    yml_fetch.assert_not_awaited()
    assert str(tilda_fetch.await_args.kwargs["dest_path"]).endswith(".json")

    kwargs = spies.insert_job.await_args.kwargs
    assert kwargs["importer_slug"] == "tilda"
    assert kwargs["file_path"].endswith(".json")
    # в пути URL нет расширения — оно дополняется из парсера
    assert kwargs["source_filename"] == "getproductslist.json"


async def test_tick_advances_next_sync_at_before_fetch(tmp_path, monkeypatch):
    spies = _patch_repo(monkeypatch)
    order = []

    async def fetch(*a, **k):
        order.append("fetch")
        return FetchResult(path=tmp_path / "x.yml", sha256="NEW", content_type="application/xml")

    spies.set_next.side_effect = lambda *a, **k: order.append("set_next")
    monkeypatch.setattr(scheduler, "fetch_feed", fetch)

    await scheduler.tick_feed_source(_deps(tmp_path), _source())

    assert order[0] == "set_next"
    assert "fetch" in order
    assert order.index("set_next") < order.index("fetch")


async def test_tick_marks_failed_on_business_error(tmp_path, monkeypatch):
    spies = _patch_repo(monkeypatch)
    monkeypatch.setattr(scheduler, "fetch_feed", AsyncMock(side_effect=FeedFetchFailed("404")))

    await scheduler.tick_feed_source(_deps(tmp_path), _source())

    spies.insert_job.assert_not_awaited()
    kwargs = spies.mark_synced.await_args.kwargs
    assert kwargs["status"] == "failed"
    assert "404" in kwargs["error"]


async def test_tick_retriable_leaves_a_trace_and_retries_next_tick(
    tmp_path, monkeypatch
):
    spies = _patch_repo(monkeypatch)
    monkeypatch.setattr(
        scheduler, "fetch_feed", AsyncMock(side_effect=FeedFetchRetriable("timeout"))
    )

    await scheduler.tick_feed_source(_deps(tmp_path), _source())

    spies.insert_job.assert_not_awaited()
    spies.mark_synced.assert_not_awaited()
    # Первую неудачу прощаем тиком, но в источнике она видна: без этого
    # компания читает «Ещё не обновлялось» и не знает, что мы стучимся.
    kwargs = spies.mark_retry.await_args.kwargs
    assert "timeout" in kwargs["error"]
    assert kwargs["retry_in"] == timedelta(0)


async def test_tick_retriable_backs_off_after_repeated_failures(tmp_path, monkeypatch):
    spies = _patch_repo(monkeypatch)
    monkeypatch.setattr(
        scheduler, "fetch_feed", AsyncMock(side_effect=FeedFetchRetriable("timeout"))
    )

    await scheduler.tick_feed_source(
        _deps(tmp_path), _source(consecutive_failures=2)
    )

    assert spies.mark_retry.await_args.kwargs["retry_in"] == timedelta(minutes=15)


async def test_tick_retriable_falls_back_to_the_feed_interval(tmp_path, monkeypatch):
    spies = _patch_repo(monkeypatch)
    monkeypatch.setattr(
        scheduler, "fetch_feed", AsyncMock(side_effect=FeedFetchRetriable("dns"))
    )

    await scheduler.tick_feed_source(
        _deps(tmp_path), _source(consecutive_failures=9, interval_hours=6)
    )

    # Ступени кончились: дальше спрашиваем ровно так же часто, как этот фид
    # вообще имеет смысл спрашивать.
    assert spies.mark_retry.await_args.kwargs["retry_in"] == timedelta(hours=6)


async def test_tick_retriable_answers_the_manual_request(tmp_path, monkeypatch):
    spies = _patch_repo(monkeypatch)
    monkeypatch.setattr(
        scheduler, "fetch_feed", AsyncMock(side_effect=FeedFetchRetriable("timeout"))
    )
    requested = datetime.now(UTC)

    await scheduler.tick_feed_source(
        _deps(tmp_path), _source(sync_requested_at=requested), force=True
    )

    # Непогашенная просьба возвращает источник в выборку мимо next_sync_at:
    # оставь мы её, одно нажатие означало бы повтор каждый тик навсегда.
    spies.clear_sync_request.assert_awaited_once()


async def test_tick_unchanged_removes_temp_file(tmp_path, monkeypatch):
    _patch_repo(monkeypatch)
    feed_file = tmp_path / "leftover.yml"
    feed_file.write_text("x", encoding="utf-8")

    async def fetch(url, *, dest_path, **k):
        Path(dest_path).write_text("x", encoding="utf-8")
        return FetchResult(path=Path(dest_path), sha256="OLD", content_type="x")

    monkeypatch.setattr(scheduler, "fetch_feed", fetch)

    deps = _deps(tmp_path)
    await scheduler.tick_feed_source(deps, _source(last_feed_hash="OLD"))

    # временный файл синка удалён (имя по job_id .yml)
    assert not any(p.name.endswith(".yml") and p != feed_file for p in tmp_path.iterdir())


async def test_tick_drive_source_uses_manifest_fingerprint_and_xml_snapshot(
    tmp_path, monkeypatch
):
    spies = _patch_repo(monkeypatch)
    manifest = SimpleNamespace(fingerprint="DRIVE-NEW")
    drive = SimpleNamespace(
        build_manifest=AsyncMock(return_value=manifest),
        download_snapshot=AsyncMock(return_value=manifest),
    )
    deps = _deps(tmp_path)
    deps.pool.fetchval.return_value = "apphome_commerceml"
    deps.google_drive_client = drive
    deps.google_drive_limits = None

    async def download(*args, **kwargs):
        destination = Path(kwargs["dest_dir"])
        destination.mkdir(parents=True)
        (destination / "drive-manifest.json").write_text("{}", encoding="utf-8")
        return manifest

    drive.download_snapshot.side_effect = download
    source = _source(
        importer_slug="apphome_commerceml",
        url="https://drive.google.com/drive/folders/apphome",
        last_feed_hash="DRIVE-OLD",
        delete_missing=False,
    )

    await scheduler.tick_feed_source(deps, source)

    drive.download_snapshot.assert_awaited_once()
    assert drive.download_snapshot.await_args.kwargs["include_suffixes"] == frozenset(
        {".xml"}
    )
    kwargs = spies.insert_job.await_args.kwargs
    assert kwargs["importer_slug"] == "apphome_commerceml"
    assert kwargs["file_path"].endswith("drive-manifest.json")
    assert kwargs["source_filename"] == "drive-manifest.json"
    assert kwargs["delete_missing"] is False
    assert spies.mark_synced.await_args.kwargs["feed_hash"] == "DRIVE-NEW"


async def test_tick_drive_unchanged_does_not_download_snapshot(tmp_path, monkeypatch):
    spies = _patch_repo(monkeypatch)
    manifest = SimpleNamespace(fingerprint="SAME")
    drive = SimpleNamespace(
        build_manifest=AsyncMock(return_value=manifest),
        download_snapshot=AsyncMock(),
    )
    deps = _deps(tmp_path)
    deps.pool.fetchval.return_value = "apphome_commerceml"
    deps.google_drive_client = drive
    deps.google_drive_limits = None

    await scheduler.tick_feed_source(
        deps,
        _source(
            importer_slug="apphome_commerceml",
            url="https://drive.google.com/drive/folders/apphome",
            last_feed_hash="SAME",
            delete_missing=False,
        ),
    )

    drive.download_snapshot.assert_not_awaited()
    spies.insert_job.assert_not_awaited()
    assert spies.mark_synced.await_args.kwargs["status"] == "skipped_unchanged"


async def test_tick_drive_source_stops_when_personal_access_is_revoked(
    tmp_path, monkeypatch
):
    spies = _patch_repo(monkeypatch)
    deps = _deps(tmp_path)
    deps.pool.fetchval.return_value = None
    deps.google_drive_client = SimpleNamespace(
        build_manifest=AsyncMock(),
        download_snapshot=AsyncMock(),
    )

    await scheduler.tick_feed_source(
        deps,
        _source(
            importer_slug="apphome_commerceml",
            url="https://drive.google.com/drive/folders/apphome",
            delete_missing=False,
        ),
    )

    deps.google_drive_client.build_manifest.assert_not_awaited()
    spies.insert_job.assert_not_awaited()
    assert spies.mark_synced.await_args.kwargs["status"] == "failed"
    assert "доступ" in spies.mark_synced.await_args.kwargs["error"]


# ── Выгрузка из нескольких файлов за авторизацией (Transistor) ────────────


def _transistor_source(**over) -> dict:
    return _source(
        url="https://assets.transistor.ru/catalog/v3/sites/products.xml",
        importer_slug="transistor",
        **over,
    )


def _dealer_deps(tmp_path) -> SimpleNamespace:
    deps = _deps(tmp_path)
    deps.transistor_login = "dealer@example.com"
    deps.transistor_password = "s3cret"
    return deps


def _fetch_recorder(hashes: dict | None = None):
    """Качалка, которая пишет файл и отдаёт заданный хеш на каждое имя."""
    seen: list[tuple[str, Path, str | None]] = []

    async def fetch(url, *, dest_path, max_mb, timeout_s, head_bytes=None, cookie=None):
        name = str(url).rsplit("/", 1)[-1]
        path = Path(dest_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"<data><product/></data>")
        seen.append((name, path, cookie))
        return FetchResult(
            path=path,
            sha256=(hashes or {}).get(name, f"hash-{name}"),
            content_type="application/xml",
        )

    fetch.seen = seen
    return fetch


async def test_tick_downloads_the_dictionaries_next_to_the_feed(tmp_path, monkeypatch):
    """Справочники обязаны лежать рядом: воркер разберёт файл уже без сети."""
    _patch_repo(monkeypatch)
    fetch = _fetch_recorder()
    monkeypatch.setattr(scheduler, "fetch_feed", fetch)
    monkeypatch.setattr(
        scheduler.transistor_auth, "cookie_for_url", AsyncMock(return_value=None)
    )

    await scheduler.tick_feed_source(_dealer_deps(tmp_path), _transistor_source())

    names = {name for name, _, _ in fetch.seen}
    assert names == {
        "products.xml",
        "groups.xml",
        "brands.xml",
        "series.xml",
        "units.xml",
        "statuses.xml",
    }
    folders = {path.parent for _, path, _ in fetch.seen}
    assert len(folders) == 1, "все файлы кладутся в одну папку задачи"


async def test_tick_sends_the_session_cookie_for_every_file(tmp_path, monkeypatch):
    _patch_repo(monkeypatch)
    fetch = _fetch_recorder()
    monkeypatch.setattr(scheduler, "fetch_feed", fetch)
    monkeypatch.setattr(
        scheduler.transistor_auth,
        "cookie_for_url",
        AsyncMock(return_value="authToken=tok-42"),
    )

    await scheduler.tick_feed_source(_dealer_deps(tmp_path), _transistor_source())

    assert fetch.seen and all(cookie == "authToken=tok-42" for _, _, cookie in fetch.seen)


async def test_a_renamed_group_changes_the_fingerprint(tmp_path, monkeypatch):
    """Отпечаток считается по ВСЕМ файлам.

    Переименование группы у поставщика не трогает products.xml, но меняет пути
    категорий — то есть раскладку товаров по каталогу. По отпечатку одного лишь
    файла товаров такой синк был бы пропущен как «ничего не изменилось».
    """
    spies = _patch_repo(monkeypatch)
    monkeypatch.setattr(
        scheduler.transistor_auth, "cookie_for_url", AsyncMock(return_value=None)
    )

    monkeypatch.setattr(scheduler, "fetch_feed", _fetch_recorder())
    await scheduler.tick_feed_source(_dealer_deps(tmp_path), _transistor_source())
    first = spies.mark_synced.await_args.kwargs["feed_hash"]

    monkeypatch.setattr(
        scheduler, "fetch_feed", _fetch_recorder({"groups.xml": "ГРУППЫ-ПЕРЕИМЕНОВАНЫ"})
    )
    await scheduler.tick_feed_source(_dealer_deps(tmp_path), _transistor_source())
    second = spies.mark_synced.await_args.kwargs["feed_hash"]

    assert first != second


async def test_rejected_dealer_login_fails_the_source_and_answers_the_request(
    tmp_path, monkeypatch
):
    """Отказ входа — такая же постоянная ошибка, как 404 на ссылке.

    Раньше она пролетала мимо обеих веток и ловилась только общим `except` в
    цикле: статус оставался `queued` («Синхронизация» в карточке навсегда),
    задача не создавалась, а непогашенная просьба гнала вход в форму каждый тик.
    """
    spies = _patch_repo(monkeypatch)
    monkeypatch.setattr(
        scheduler.transistor_auth,
        "cookie_for_url",
        AsyncMock(
            side_effect=scheduler.transistor_auth.TransistorAuthFailed(
                "Transistor не принял логин или пароль"
            )
        ),
    )

    await scheduler.tick_feed_source(
        _dealer_deps(tmp_path),
        _transistor_source(sync_requested_at=datetime.now(UTC)),
        force=True,
    )

    spies.insert_job.assert_not_awaited()
    kwargs = spies.mark_synced.await_args.kwargs
    assert kwargs["status"] == "failed"
    assert "логин" in kwargs["error"]
    spies.clear_sync_request.assert_awaited_once()


async def test_dealer_login_outage_is_retried_with_a_trace(tmp_path, monkeypatch):
    spies = _patch_repo(monkeypatch)
    monkeypatch.setattr(
        scheduler.transistor_auth,
        "cookie_for_url",
        AsyncMock(
            side_effect=scheduler.transistor_auth.TransistorAuthRetriable(
                "форма входа Transistor вернула 502"
            )
        ),
    )

    await scheduler.tick_feed_source(
        _dealer_deps(tmp_path),
        _transistor_source(sync_requested_at=datetime.now(UTC)),
        force=True,
    )

    spies.insert_job.assert_not_awaited()
    spies.mark_synced.assert_not_awaited()
    assert "502" in spies.mark_retry.await_args.kwargs["error"]
    spies.clear_sync_request.assert_awaited_once()
