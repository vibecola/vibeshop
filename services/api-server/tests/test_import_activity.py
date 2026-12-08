"""Журнал действий импорта: какой прогон что поменял у товара.

Импорт ходит по `/internal` с X-Admin-Token, сессии нет, и до сих пор в журнал
попадала одна строка на `finalize` без номера задачи. На вопрос «почему у
товара сменилась цена» ответа не было вовсе. Здесь стережём три вещи:

* событие пишется только тогда, когда у товара правда что-то поменялось;
* товары, созданные прогоном, не пишутся поштучно: первый импорт поставщика
  это тысячи строк, и итог по ним один, в отчёте о задаче;
* у каждого события есть `job_id` задачи импортёра.
"""
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import ANY, AsyncMock, MagicMock, patch
from uuid import UUID

import pytest

from app.models.activity import ActivityAction, ActivityActorKind, ActivityEntity
from app.models.products import ImportJobRef
from app.repositories.products import ProductRepository
from app.services.import_products import ProductImportService

JOB_ID = UUID("7f1c2d3e-0000-4000-8000-000000000001")
FEED_ID = UUID("3ca989c3-721d-40e8-b94b-c5b228c8fb8f")
JOB = ImportJobRef(job_id=JOB_ID, feed_source_id=FEED_ID)


def _service(repo=None):
    repo = repo or MagicMock(spec=ProductRepository)
    conn = MagicMock()

    @asynccontextmanager
    async def _txn():
        yield

    conn.transaction = _txn
    repo.pool = MagicMock()

    @asynccontextmanager
    async def _acquire():
        yield conn

    repo.pool.acquire = _acquire
    repo.fetch_import_groups = AsyncMock(return_value={})
    return ProductImportService(repo), repo, conn


def _state(**overrides):
    """Прежнее состояние товара таким, каким его отдаёт fetch_import_state."""
    base = {
        "group_id": 10,
        "name": "Панель МДФ",
        "price": Decimal("1290.00"),
        "description": "Описание",
        "is_custom": False,
        "discount_percent": None,
        "old_price": None,
        "unit": "шт",
        "quantity": Decimal("5"),
        "brand": None,
        "about_product": None,
        "equipment": None,
        "warranty": None,
        "extra_info": None,
        "deleted_at": None,
        "attribute_value_ids": [],
    }
    base.update(overrides)
    return base


ROW = {
    "group_key": "G1",
    "sku": "SKU-1",
    "name": "Панель МДФ",
    "category_id": 5,
    "price": "1290",
    "description": "Описание",
    "quantity": "5",
}


def _wire_existing(repo, state):
    repo.upsert_import_group = AsyncMock(return_value=10)
    repo.prefetch_import_product_ids = AsyncMock(return_value={"SKU-1": 7})
    repo.fetch_import_state = AsyncMock(return_value={7: state})
    repo.resolve_attributes_bulk = AsyncMock(return_value={})
    repo.bulk_insert_import_products = AsyncMock(return_value={})
    repo.bulk_update_import_products = AsyncMock()
    repo.replace_product_attributes_bulk = AsyncMock()


@pytest.mark.asyncio
async def test_unchanged_product_is_neither_rewritten_nor_logged():
    service, repo, _ = _service()
    _wire_existing(repo, _state())

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()) as log:
        result = await service.apply_batch(1, [dict(ROW)], job=JOB)

    # Статус для импортёра прежний: его сводка считает created + updated.
    assert result["SKU-1"]["status"] == "updated"
    # ...но переиндексировать нечего: документ в поиске тот же.
    assert result["SKU-1"]["changed"] is False
    repo.bulk_update_import_products.assert_not_awaited()
    log.assert_not_awaited()


@pytest.mark.asyncio
async def test_changed_price_is_logged_with_job_and_before_after():
    service, repo, _ = _service()
    _wire_existing(repo, _state())

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()) as log:
        result = await service.apply_batch(1, [{**ROW, "price": "1190"}], job=JOB)

    assert result["SKU-1"]["changed"] is True
    updated = repo.bulk_update_import_products.await_args.args[1]
    assert [pid for pid, _, _ in updated] == [7]

    (events,) = log.await_args.args[1:]
    assert len(events) == 1
    event = events[0]
    assert event["action"] == ActivityAction.UPDATED
    assert event["entity_type"] == ActivityEntity.PRODUCT
    assert event["entity_id"] == 7
    assert event["company_id"] == 1
    assert event["metadata"]["fields"] == ["price"]
    assert event["metadata"]["changes"] == {"price": [1290.0, 1190.0]}
    assert event["metadata"]["job_id"] == str(JOB_ID)
    assert event["metadata"]["feed_source_id"] == str(FEED_ID)


@pytest.mark.asyncio
async def test_description_change_past_journal_truncation_is_still_written():
    """Журнал обрезает строки до 200 знаков для показа. Решение «переписать или
    нет» по обрезанным значениям потеряло бы правку описания после 200-го знака."""
    long_text = "а" * 300
    service, repo, _ = _service()
    _wire_existing(repo, _state(description=long_text))

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()) as log:
        await service.apply_batch(1, [{**ROW, "description": long_text + "б"}], job=JOB)

    repo.bulk_update_import_products.assert_awaited_once()
    event = log.await_args.args[1][0]
    assert event["metadata"]["fields"] == ["description"]
    # Описание не в белом списке: значения в журнал не едут, только имя поля.
    assert "changes" not in event["metadata"]


@pytest.mark.asyncio
async def test_changed_attributes_are_named_but_values_are_not_copied():
    service, repo, _ = _service()
    _wire_existing(repo, _state(attribute_value_ids=[555]))
    repo.resolve_attributes_bulk = AsyncMock(return_value={("Цвет", "Белый"): [556]})

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()) as log:
        await service.apply_batch(1, [{**ROW, "attributes": {"Цвет": "Белый"}}], job=JOB)

    event = log.await_args.args[1][0]
    assert event["metadata"]["fields"] == ["attributes"]
    ids, rows = repo.replace_product_attributes_bulk.await_args.args[1:3]
    assert ids == [7]
    assert rows == [(7, 556, 0)]


@pytest.mark.asyncio
async def test_unchanged_attributes_are_not_rewritten():
    service, repo, _ = _service()
    _wire_existing(repo, _state(attribute_value_ids=[555]))
    repo.resolve_attributes_bulk = AsyncMock(return_value={("Цвет", "Белый"): [555]})

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()):
        await service.apply_batch(1, [{**ROW, "attributes": {"Цвет": "Белый"}}], job=JOB)

    ids, rows = repo.replace_product_attributes_bulk.await_args.args[1:3]
    assert ids == []
    assert rows == []


@pytest.mark.asyncio
async def test_returned_product_is_restored():
    service, repo, _ = _service()
    _wire_existing(repo, _state(deleted_at=datetime(2026, 9, 1, tzinfo=UTC)))

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()) as log:
        await service.apply_batch(1, [dict(ROW)], job=JOB)

    repo.bulk_update_import_products.assert_awaited_once()
    event = log.await_args.args[1][0]
    assert event["action"] == ActivityAction.RESTORED
    assert event["metadata"]["fields"] == ["deleted_at"]


@pytest.mark.asyncio
async def test_created_products_are_not_logged_one_by_one():
    service, repo, _ = _service()
    repo.upsert_import_group = AsyncMock(return_value=10)
    repo.prefetch_import_product_ids = AsyncMock(return_value={})
    repo.fetch_import_state = AsyncMock(return_value={})
    repo.resolve_attributes_bulk = AsyncMock(return_value={})
    repo.bulk_insert_import_products = AsyncMock(return_value={"SKU-1": 99})
    repo.bulk_update_import_products = AsyncMock()
    repo.replace_product_attributes_bulk = AsyncMock()

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()) as log:
        result = await service.apply_batch(1, [dict(ROW)], job=JOB)

    assert result["SKU-1"] == {
        "status": "created", "product_id": 99, "changed": True,
        # Новый товар пишется черновиком — опубликует его только шаг после фото.
        "published": False, "images_unchanged": None, "errors": [],
    }
    log.assert_not_awaited()


@pytest.mark.asyncio
async def test_import_events_name_the_importer_as_the_actor():
    from app.services.import_products import import_event

    event = import_event(
        ActivityAction.DELETED, product_id=7, company_id=1, job=JOB, metadata={}
    )

    assert event["actor_kind"] == ActivityActorKind.SERVICE
    assert event["actor_label"] == "catalog-importer"
    assert event["actor_user_id"] is None
    assert event["source"] == "import"


# --- Фото и публикация ---------------------------------------------------------


def _ready():
    return {
        "exists": True,
        "image_count": 1,
        "missing_axis_attrs": [],
        "price": 100,
        "company_id": 1,
        "group_deleted_at": None,
        "group_is_active": True,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("replaced", "new_product", "logged"),
    [(True, False, True), (True, True, False), (False, False, False)],
)
async def test_photo_replacement_is_logged_only_for_existing_products(
    replaced, new_product, logged
):
    service, repo, conn = _service()
    repo.attach_images = AsyncMock(return_value=replaced)
    repo.get_publish_readiness = AsyncMock(return_value=_ready())
    repo.mark_product_published = AsyncMock(return_value=False)

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()) as log:
        await service.attach_images_batch(
            1,
            [{
                "product_id": 42,
                "image_urls": ["a", "b"],
                "publish": False,
                "new_product": new_product,
            }],
            job=JOB,
        )

    events = log.await_args.args[1] if log.await_count else []
    assert [e["action"] for e in events] == ([ActivityAction.IMAGE_ADDED] if logged else [])
    if logged:
        assert events[0]["entity_id"] == 42
        assert events[0]["metadata"]["images"] == 2
        assert events[0]["metadata"]["job_id"] == str(JOB_ID)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("flipped", "new_product", "logged"),
    [(True, False, True), (True, True, False), (False, False, False)],
)
async def test_publication_is_logged_only_when_import_flipped_it(flipped, new_product, logged):
    service, repo, _ = _service()
    repo.get_publish_readiness = AsyncMock(return_value=_ready())
    repo.mark_product_published = AsyncMock(return_value=flipped)

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()) as log:
        result = await service.publish_product_if_ready(
            1, 42, True, job=JOB, new_product=new_product
        )

    assert result["published"] is True
    events = log.await_args.args[1] if log.await_count else []
    assert [e["action"] for e in events] == ([ActivityAction.PUBLISHED] if logged else [])


@pytest.mark.asyncio
async def test_mark_product_published_reports_whether_it_flipped():
    conn = MagicMock()
    conn.execute = AsyncMock(return_value="UPDATE 0")

    flipped = await ProductRepository(MagicMock()).mark_product_published(conn, 42)

    assert flipped is False
    sql = " ".join(conn.execute.await_args.args[0].split())
    assert "is_published IS NOT TRUE" in sql


@pytest.mark.asyncio
@patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock)
async def test_attach_images_reports_whether_the_set_changed(_enqueue):
    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=7)
    conn.fetch = AsyncMock(return_value=[{"id": 1, "image_url": "a", "thumbnail_url": None}])

    changed = await ProductRepository(MagicMock()).attach_images(
        conn, 42, ["a"], False, company_id=7
    )
    assert changed is False

    conn.fetch = AsyncMock(side_effect=[[], [{"id": 1}]])
    changed = await ProductRepository(MagicMock()).attach_images(
        conn, 42, ["a"], False, company_id=7
    )
    assert changed is True


# --- finalize и отчёт о задаче -------------------------------------------------


@pytest.mark.asyncio
async def test_finalize_logs_each_hidden_product_with_the_job():
    service, repo, _ = _service()
    repo.delete_missing_products = AsyncMock(
        return_value=[{"product_id": 7, "sku": "A"}, {"product_id": 8, "sku": "B"}]
    )
    repo.delete_empty_groups = AsyncMock(return_value=1)

    with (
        patch("app.services.import_products.record_activity_events", new=AsyncMock()) as log,
        patch("app.services.import_products.record_user_activity", new=AsyncMock()) as summary,
    ):
        await service.finalize(1, ["C"], True, job=JOB)

    events = log.await_args.args[1]
    assert [(e["action"], e["entity_id"]) for e in events] == [
        (ActivityAction.DELETED, 7),
        (ActivityAction.DELETED, 8),
    ]
    assert events[0]["metadata"] == {"sku": "A", "job_id": str(JOB_ID), "feed_source_id": str(FEED_ID)}
    # Итог задачи пишет отчёт импортёра, а не finalize: его зовут не всегда.
    summary.assert_not_awaited()


@pytest.mark.asyncio
async def test_finalize_without_job_keeps_the_old_summary():
    """Импортёр старой версии номер задачи не шлёт и отчёта не вызывает. Пока он
    не выкачен, итог остаётся в finalize, иначе журнал на это время ослепнет."""
    service, repo, _ = _service()
    repo.delete_missing_products = AsyncMock(return_value=[])
    repo.delete_empty_groups = AsyncMock(return_value=0)

    with (
        patch("app.services.import_products.record_activity_events", new=AsyncMock()),
        patch("app.services.import_products.record_user_activity", new=AsyncMock()) as summary,
    ):
        await service.finalize(1, ["C"], True)

    assert summary.await_args.kwargs["action"] == ActivityAction.IMPORT_FINISHED


@pytest.mark.asyncio
async def test_job_report_is_one_event_with_counts_from_both_sides():
    from app.models.products import ImportJobReport

    service, repo, _ = _service()
    report = ImportJobReport(
        company_id=1,
        job_id=JOB_ID,
        feed_source_id=FEED_ID,
        status="done",
        created=15244,
        processed_existing=3,
        deleted=2,
        errors=0,
        pending_category=0,
    )

    with (
        patch(
            "app.services.import_products.count_job_events",
            new=AsyncMock(return_value={"updated": 2, "restored": 1}),
        ),
        patch("app.services.import_products.record_user_activity", new=AsyncMock()) as summary,
    ):
        await service.report_job(report)

    kwargs = summary.await_args.kwargs
    assert kwargs["action"] == ActivityAction.IMPORT_FINISHED
    assert kwargs["entity_type"] == ActivityEntity.IMPORT
    assert kwargs["company_id"] == 1
    assert kwargs["actor_label"] == "catalog-importer"
    assert kwargs["metadata"] == {
        "job_id": str(JOB_ID),
        "feed_source_id": str(FEED_ID),
        "status": "done",
        "created": 15244,
        "changed": 2,
        "restored": 1,
        "deleted": 2,
        "errors": 0,
        "pending_category": 0,
    }


# --- Запись и чтение -------------------------------------------------------------


@pytest.mark.asyncio
async def test_bulk_record_is_one_statement():
    from app.repositories.activity import ActivityRepository

    pool = MagicMock()
    pool.execute = AsyncMock()
    event = {
        "action": "updated",
        "entity_type": "product",
        "entity_id": 7,
        "actor_user_id": None,
        "company_id": 1,
        "specialist_id": None,
        "actor_kind": "service",
        "actor_label": "catalog-importer",
        "source": "import",
        "metadata": {"job_id": "x"},
    }

    await ActivityRepository(pool).record_events([event, {**event, "entity_id": 8}])

    pool.execute.assert_awaited_once()
    sql, *args = pool.execute.await_args.args
    assert "unnest" in sql
    # Порядок параметров: actor_user_id, company_id, specialist_id, actor_kind,
    # actor_label, action, entity_type, entity_id, source, metadata.
    assert args[5] == ["updated", "updated"]
    assert args[7] == [7, 8]
    assert args[9] == ['{"job_id": "x"}', '{"job_id": "x"}']


@pytest.mark.asyncio
async def test_record_activity_events_swallows_failures():
    from app.services.activity import record_activity_events

    with patch(
        "app.services.activity.ActivityRepository.record_events",
        new=AsyncMock(side_effect=RuntimeError("journal is down")),
    ):
        await record_activity_events(MagicMock(), [{"action": "updated"}])


@pytest.mark.asyncio
async def test_feed_can_be_filtered_by_import_job():
    from app.repositories.activity_log import ActivityLogRepository

    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])

    await ActivityLogRepository(pool).list_events(job_id=str(JOB_ID), limit=10)

    sql, *args = pool.fetch.await_args.args
    assert "metadata->>'job_id' = $1" in sql
    assert args[0] == str(JOB_ID)


@pytest.mark.asyncio
async def test_group_recategorized_by_import_marks_unchanged_product_changed():
    """Папку сопоставили — импорт поставил группе категорию, строка товара та же.

    Документ в поиске при этом другой (категория, публичность), и товар обязан
    попасть в переиндексацию, хотя переписывать его строку незачем.
    """
    service, repo, _ = _service()
    _wire_existing(repo, _state())
    repo.fetch_import_groups = AsyncMock(side_effect=[
        {"G1": (10, None, "панели")},
        {"G1": (10, 5, "панели")},
    ])

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()):
        result = await service.apply_batch(1, [dict(ROW)], job=JOB)

    assert result["SKU-1"]["status"] == "updated"
    assert result["SKU-1"]["changed"] is True
    repo.bulk_update_import_products.assert_not_awaited()


@pytest.mark.asyncio
async def test_attribute_only_change_marks_product_changed():
    """Атрибуты пишутся мимо строки товара, но в документе они есть."""
    service, repo, _ = _service()
    _wire_existing(repo, _state(attribute_value_ids=[]))
    repo.resolve_attributes_bulk = AsyncMock(return_value={("Цвет", "Белый"): [3]})

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()):
        result = await service.apply_batch(
            1, [{**ROW, "attributes": {"Цвет": "Белый"}}], job=JOB
        )

    assert result["SKU-1"]["changed"] is True
    repo.bulk_update_import_products.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_images_batch_returns_products_whose_document_changed():
    """Фото заменены или публикация включена — товар в переиндексацию; иначе нет."""
    service, repo, _ = _service()
    repo.attach_images = AsyncMock(side_effect=[True, False, False])
    service._publish_product_if_ready_in_tx = AsyncMock(side_effect=[
        {"flipped": False}, {"flipped": True}, {"flipped": False},
    ])
    images = [
        {"product_id": pid, "image_urls": ["u"], "publish": True, "new_product": False}
        for pid in (1, 2, 3)
    ]

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()):
        changed = await service.attach_images_batch(1, images, job=JOB)

    assert changed == [1, 2]



@pytest.mark.asyncio
@pytest.mark.parametrize("is_published", [True, False])
async def test_existing_product_reports_its_current_publication(is_published):
    """Импорт флаг не трогает — ответ несёт тот, что стоит у товара сейчас."""
    service, repo, _ = _service()
    _wire_existing(repo, _state(is_published=is_published))

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()):
        result = await service.apply_batch(1, [dict(ROW)], job=JOB)

    assert result["SKU-1"]["published"] is is_published


# ── характеристики из файла выгрузки ────────────────────────────────────────

_OWN = {("защита", "ip44"): 31, ("цвет", "белый"): 32}


@pytest.mark.asyncio
async def test_existing_value_keeps_its_spelling_and_order_is_not_a_change():
    """«IP44» из кабинета не становится «Ip44», перестановка колонок — не правка."""
    service, repo, _ = _service()
    _wire_existing(repo, _state(attribute_value_ids=[31, 32], attribute_pairs=_OWN))

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()):
        result = await service.apply_batch(1, [{
            **ROW, "attributes": {"Цвет": "Белый", "Защита": "IP44"},
        }], job=JOB)

    assert result["SKU-1"]["changed"] is False
    # Своих значений не ищем и не заводим.
    repo.resolve_attributes_bulk.assert_awaited_once_with(ANY, set())
    repo.replace_product_attributes_bulk.assert_awaited_once_with(ANY, [], [])


@pytest.mark.asyncio
async def test_new_value_is_added_next_to_kept_ones():
    service, repo, _ = _service()
    _wire_existing(repo, _state(attribute_value_ids=[31, 32], attribute_pairs=_OWN))
    repo.resolve_attributes_bulk = AsyncMock(return_value={("Цвет", "Серый"): [40]})

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()):
        result = await service.apply_batch(1, [{
            **ROW, "attributes": {"Защита": "IP44", "Цвет": "Серый"},
        }], job=JOB)

    assert result["SKU-1"]["changed"] is True
    repo.resolve_attributes_bulk.assert_awaited_once_with(ANY, {("Цвет", "Серый")})
    repo.replace_product_attributes_bulk.assert_awaited_once_with(
        ANY, [7], [(7, 31, 0), (7, 40, 1)]
    )



@pytest.mark.asyncio
async def test_discount_percent_not_sent_is_kept():
    """Скидку в процентах ставят руками; файл её не несёт — и не стирает."""
    service, repo, _ = _service()
    _wire_existing(repo, _state(discount_percent=40))

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()):
        result = await service.apply_batch(1, [dict(ROW)], job=JOB)

    assert result["SKU-1"]["changed"] is False
    repo.bulk_update_import_products.assert_not_awaited()


@pytest.mark.asyncio
async def test_discount_percent_sent_is_written():
    service, repo, _ = _service()
    _wire_existing(repo, _state(discount_percent=40))

    with patch("app.services.import_products.record_activity_events", new=AsyncMock()):
        result = await service.apply_batch(1, [{**ROW, "discount_percent": 10}], job=JOB)

    assert result["SKU-1"]["changed"] is True
    written = repo.bulk_update_import_products.await_args.args[1][0][2]
    assert written.discount_percent == 10
