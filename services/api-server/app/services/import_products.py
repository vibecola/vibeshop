from __future__ import annotations

from typing import Any

import asyncpg
import asyncpg.exceptions
from pydantic import TypeAdapter, ValidationError

from app.models import ImportProductItem
from app.models.activity import (
    ActivityAction,
    ActivityActorKind,
    ActivityEntity,
    ActivitySource,
)
from app.models.products import ImportJobRef, ImportJobReport
from app.repositories.products import ProductRepository
from app.services.activity import (
    count_job_events,
    record_activity_events,
    record_user_activity,
)
from app.services.filter_layer.recompute import schedule_company
from app.services.product_publication import evaluate_product_publish_readiness
from app.utils.activity_diff import normalize_value, tracked_fields
from app.utils.logging import get_logger

logger = get_logger("services.import_products")

_item_adapter = TypeAdapter(ImportProductItem)

IMPORTER_LABEL = "catalog-importer"

# Колонки товара, которые пишет импорт, в порядке `bulk_update_import_products`.
# Ключ журнала для group_id свой: в белом списке он называется так же, как в
# ручной правке товара, и «перенесли в другую группу» читается одинаково.
_IMPORT_FIELDS = (
    "group_id", "name", "price", "description", "is_custom", "discount_percent",
    "old_price", "unit", "quantity", "brand", "about_product", "equipment",
    "warranty", "extra_info",
)
_JOURNAL_NAMES = {"group_id": "product_group_id"}


def import_event(
    action: ActivityAction,
    *,
    product_id: int,
    company_id: int,
    job: ImportJobRef | None,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    """Событие журнала о товаре от имени импортёра.

    Актор машинный: ручки `/internal` зовёт catalog-importer по X-Admin-Token,
    человека за запросом нет. Номер задачи едет в metadata, по нему экран
    собирает «всё, что сделал этот прогон».
    """
    return {
        "action": action,
        "entity_type": ActivityEntity.PRODUCT,
        "entity_id": product_id,
        "actor_user_id": None,
        "company_id": company_id,
        "specialist_id": None,
        "actor_kind": ActivityActorKind.SERVICE,
        "actor_label": IMPORTER_LABEL,
        "source": ActivitySource.IMPORT,
        "metadata": {**metadata, **_job_metadata(job)},
    }


def _job_metadata(job: ImportJobRef | None) -> dict[str, Any]:
    if job is None or job.job_id is None:
        return {}
    return {"job_id": str(job.job_id), "feed_source_id": _str_or_none(job.feed_source_id)}


def _str_or_none(value: Any) -> str | None:
    # UUID в metadata не ляжет: JSONB пишется через json.dumps.
    return None if value is None else str(value)


def _incoming_values(item: ImportProductItem, group_id: int) -> dict[str, Any]:
    return {
        "group_id": group_id,
        "name": item.name,
        "price": item.price,
        "description": item.description,
        "is_custom": item.is_custom,
        "discount_percent": item.discount_percent,
        "old_price": item.old_price,
        "unit": item.unit,
        "quantity": item.quantity,
        "brand": item.brand,
        "about_product": item.about_product,
        "equipment": item.equipment,
        "warranty": item.warranty,
        "extra_info": item.extra_info,
    }


def _product_changes(
    before: dict[str, Any], after: dict[str, Any], attrs_changed: bool
) -> dict[str, Any] | None:
    """Что поменялось у существующего товара; None — ничего.

    Сравнение точное, не через `normalize_value`: тот режет строки до 200
    знаков для показа, и правка описания после 200-го знака выглядела бы
    отсутствием правки. А это решение не только про журнал — по нему товар
    пропускается при записи. Decimal из базы и из запроса сравниваются
    численно, `Decimal('10.00') == Decimal('10')`.
    """
    changed = [field for field in _IMPORT_FIELDS if before.get(field) != after[field]]
    restored = before.get("deleted_at") is not None
    if restored:
        changed.append("deleted_at")
    names = sorted(
        {_JOURNAL_NAMES.get(field, field) for field in changed}
        | ({"attributes"} if attrs_changed else set())
    )
    if not names:
        return None
    allowed = tracked_fields(ActivityEntity.PRODUCT)
    values = {**after, "deleted_at": None}
    changes = {
        _JOURNAL_NAMES.get(field, field): [
            normalize_value(before.get(field)),
            normalize_value(values[field]),
        ]
        for field in changed
        if _JOURNAL_NAMES.get(field, field) in allowed
    }
    metadata: dict[str, Any] = {"fields": names}
    if changes:
        metadata["changes"] = changes
    return {"restored": restored, "metadata": metadata}


_FIELD_NAMES: dict[str, str] = {
    "name": "название",
    "price": "цена",
    "old_price": "старая цена",
    "sku": "артикул",
    "group_key": "группа",
    "category_id": "категория",
    "discount_percent": "скидка",
    "quantity": "количество",
    "unit": "единица измерения",
    "brand": "бренд",
    "description": "описание",
}


def _translate_error(err: dict) -> str:
    field = _FIELD_NAMES.get(str(err["loc"][-1]), str(err["loc"][-1])) if err["loc"] else "значение"
    t = err["type"]
    ctx = err.get("ctx", {})
    if t == "missing":
        return f"{field}: обязательное поле"
    if t == "greater_than_equal":
        return f"{field}: должно быть ≥ {ctx.get('ge', 0)}"
    if t == "less_than_equal":
        return f"{field}: должно быть ≤ {ctx.get('le')}"
    if t == "greater_than":
        return f"{field}: должно быть > {ctx.get('gt')}"
    if t == "string_too_short":
        return f"{field}: минимум {ctx.get('min_length', 1)} символ"
    if t == "string_too_long":
        return f"{field}: максимум {ctx.get('max_length')} символов"
    if t in ("int_parsing", "decimal_parsing", "float_parsing"):
        return f"{field}: ожидается число"
    if t == "bool_parsing":
        return f"{field}: ожидается true/false"
    if t == "literal_error":
        return f"{field}: недопустимое значение (допустимо: {ctx.get('expected')})"
    return f"{field}: некорректное значение"


def _cap(s: str) -> str:
    return s[0].upper() + s[1:] if s else s


def _split_products(
    raw: list[dict],
) -> tuple[list[ImportProductItem], dict[str, dict]]:
    valid: list[ImportProductItem] = []
    errors: dict[str, dict] = {}
    for item in raw:
        sku = item.get("sku") or f"row-{len(valid) + len(errors)}"
        try:
            valid.append(_item_adapter.validate_python(item))
        except ValidationError as e:
            errors[sku] = {
                "status": "error",
                "product_id": None,
                "errors": [_cap(_translate_error(err)) for err in e.errors()],
            }
    return _reject_duplicate_skus(valid, errors)


def _reject_duplicate_skus(
    valid: list[ImportProductItem], errors: dict[str, dict]
) -> tuple[list[ImportProductItem], dict[str, dict]]:
    """Один артикул у разных товаров батча — ошибка всех его строк.

    Вставка идёт одним `INSERT ... unnest`, и второй такой же SKU ронял весь
    батч на `products_company_sku_unique` (500, импортёр повторял его без
    конца). Взять одну из строк молча нельзя: у разных товаров разные цены,
    и какая из них настоящая, знает только компания. Точные повторы одной
    строки не мешают никому — из них остаётся первая.
    """
    by_sku: dict[str, list[ImportProductItem]] = {}
    for item in valid:
        by_sku.setdefault(item.sku, []).append(item)
    conflicting = {
        sku for sku, items in by_sku.items()
        if len(items) > 1 and any(it != items[0] for it in items[1:])
    }
    kept: list[ImportProductItem] = []
    seen: set[str] = set()
    for item in valid:
        if item.sku in conflicting or item.sku in seen:
            continue
        seen.add(item.sku)
        kept.append(item)
    for sku in conflicting:
        errors[sku] = {
            "status": "error",
            "product_id": None,
            "errors": [
                f"Артикул «{sku}» стоит у {len(by_sku[sku])} разных товаров. "
                "Дайте каждому товару свой артикул"
            ],
        }
    return kept, errors


_CATEGORY_PROBLEMS = {
    "not_found": (
        "Категория [#{id}] не найдена — возможно, её удалили. "
        "Укажите другую или впишите название папки"
    ),
    "not_verified": (
        "Категория [#{id}] ещё не проверена модератором. "
        "Укажите другую или впишите название папки"
    ),
}


def _explicit_category(item: ImportProductItem) -> int | None:
    return item.category_id if item.category_explicit else None


async def _reject_bad_categories(
    conn: asyncpg.Connection,
    company_id: int,
    products: list[ImportProductItem],
    results: dict[str, dict],
) -> list[ImportProductItem]:
    """Строки с негодной категорией `[#id]` — ошибкой, остальные дальше.

    Молча положить такой товар без категории нельзя: человек указал её явно, и
    товар, пропавший с витрины без объяснения, хуже ошибки строки.

    Непроверенная категория не годится только для переноса. Товар, который в
    ней уже лежит, выгрузка пишет с её номером, и отказ на обратной загрузке
    сделал бы файл незагружаемым целиком (у компании 17 так 3400 товаров).
    """
    ids = sorted({cid for it in products if (cid := _explicit_category(it)) is not None})
    if not ids:
        return products
    problems = await ProductRepository.check_import_categories(conn, ids)
    if "not_verified" in problems.values():
        current = await ProductRepository.current_import_categories(
            conn, company_id,
            [it.sku for it in products if problems.get(_explicit_category(it)) == "not_verified"],
        )
    else:
        current = {}
    if not problems:
        return products
    kept: list[ImportProductItem] = []
    for item in products:
        category_id = _explicit_category(item)
        reason = problems.get(category_id)
        if reason == "not_verified" and current.get(item.sku) == category_id:
            reason = None
        if reason is None:
            kept.append(item)
            continue
        results[item.sku] = {
            "status": "error",
            "product_id": None,
            "errors": [_CATEGORY_PROBLEMS[reason].format(id=item.category_id)],
        }
    return kept


class ProductImportService:
    def __init__(self, repo: ProductRepository):
        self.repo = repo

    async def validate_batch(
        self, company_id: int, raw_products: list[dict]
    ) -> dict[str, dict]:
        """Validate product batch without writing to DB. Returns {sku: {status, errors}}."""
        products, results = _split_products(raw_products)
        if any(_explicit_category(it) is not None for it in products):
            async with self.repo.pool.acquire() as conn:
                products = await _reject_bad_categories(conn, company_id, products, results)
        for item in products:
            results[item.sku] = {"status": "ok", "errors": [], "product_id": None}
        return results

    async def apply_batch(
        self,
        company_id: int,
        raw_products: list[dict],
        job: ImportJobRef | None = None,
    ) -> dict[str, dict]:
        """Upsert products and groups. Returns {sku: {status, product_id}}.

        Bulk-oriented: instead of ~14 sequential round-trips per product
        (the old N+1), the whole batch resolves attributes and upserts products
        in a fixed handful of statements.

        Существующий товар переписывается, только если у него что-то поменялось,
        и ровно тогда же пишется событие журнала с номером задачи. Статус для
        импортёра остаётся `updated` в обоих случаях: его сводка считает
        created + updated, и «товар уже был» для неё то же, что раньше.
        Созданные товары поштучно не пишутся: итог по ним один, в отчёте о
        задаче (`report_job`).
        """
        products, results = _split_products(raw_products)
        events: list[dict[str, Any]] = []

        try:
            async with self.repo.pool.acquire() as conn:
                async with conn.transaction():
                    products = await _reject_bad_categories(conn, company_id, products, results)
                    # 1. Upsert groups (one query per distinct group_key).
                    # Группа без категории — нормальный случай: папка ещё не
                    # сопоставлена, товар ляжет черновиком «ждёт категории».
                    group_keys = list(dict.fromkeys(it.group_key for it in products))
                    # До снимка «до»: иначе смена категории у принятой группы не
                    # попала бы в `regrouped` и прошла мимо переиндексации.
                    await self.repo.adopt_keyless_import_groups(
                        conn, company_id, [(it.group_key, it.sku) for it in products]
                    )
                    groups_before = await self.repo.fetch_import_groups(
                        conn, company_id, group_keys
                    )
                    group_key_to_id: dict[str, int] = {}
                    for item in products:
                        if item.group_key in group_key_to_id:
                            continue
                        group_key_to_id[item.group_key] = await self.repo.upsert_import_group(
                            conn, company_id, item.group_key, item.category_id,
                            item.source_category_norm,
                            explicit=_explicit_category(item) is not None,
                        )

                    valid_items = list(products)
                    if not valid_items:
                        return results

                    # Группа, которой импорт сменил категорию или папку: строка
                    # товара та же, а документ в поиске — другой.
                    groups_after = await self.repo.fetch_import_groups(
                        conn, company_id, group_keys
                    )
                    regrouped = {
                        key for key, before_group in groups_before.items()
                        if groups_after.get(key) != before_group
                    }
                    # Что поменялось в индексе, знает только этот метод: импортёр
                    # по `changed` собирает товары для переиндексации в конце
                    # задачи, и неизменённый товар в неё не попадает.
                    changed_ids: set[int] = set()

                    # 3. Prefetch existing product ids and their current values
                    existing = await self.repo.prefetch_import_product_ids(
                        conn, company_id, [it.sku for it in valid_items]
                    )
                    state = await self.repo.fetch_import_state(
                        conn, sorted(set(existing.values()))
                    )

                    # 4. Resolve every attribute pair in the batch (a few queries)
                    def own_values(item: ImportProductItem) -> dict[tuple[str, str], int]:
                        before = state.get(existing[item.sku]) if item.sku in existing else None
                        return (before or {}).get("attribute_pairs") or {}

                    # Значение, которое у товара уже есть без учёта регистра,
                    # берётся его же: импорт приводит всё к «С заглавной», и
                    # файл выгрузки иначе переписал бы «IP44» в «Ip44».
                    attr_pairs = {
                        (name, val)
                        for it in valid_items
                        for name, val in (it.attributes or {}).items()
                        if val and (name.lower(), val.lower()) not in own_values(it)
                    }
                    av_lookup = await self.repo.resolve_attributes_bulk(conn, attr_pairs)

                    def attr_ids(item: ImportProductItem) -> list[int]:
                        # Одно значение фида может стать несколькими («Хром;белый»
                        # → Хром, Белый) или ни одним («Любой» — не значение):
                        # так решила таблица соответствий (NEC-591).
                        own = own_values(item)
                        ids: list[int] = []
                        for name, val in (item.attributes or {}).items():
                            if not val:
                                continue
                            mine = own.get((name.lower(), val.lower()))
                            for vid in [mine] if mine else av_lookup[(name, val)]:
                                if vid not in ids:
                                    ids.append(vid)
                        return ids

                    # 5. Bulk insert new + bulk update the existing that changed
                    to_insert = [
                        (group_key_to_id[it.group_key], it)
                        for it in valid_items if it.sku not in existing
                    ]
                    to_update = []
                    attrs_to_replace: set[int] = set()
                    for it in valid_items:
                        if it.sku not in existing:
                            continue
                        pid = existing[it.sku]
                        group_id = group_key_to_id[it.group_key]
                        before = state.get(pid)
                        if it.group_key in regrouped:
                            changed_ids.add(pid)
                        if before is not None and "discount_percent" not in it.model_fields_set:
                            # Скидку в процентах ставят руками, ни шаблон, ни
                            # фиды её не несут: не прислали — не трогаем, иначе
                            # загрузка выгрузки стёрла бы её у каждого товара.
                            it.discount_percent = before.get("discount_percent")
                        if before is None:
                            # Строку не прочитали — переписываем как раньше, без
                            # события: сравнивать не с чем.
                            to_update.append((pid, group_id, it))
                            attrs_to_replace.add(pid)
                            changed_ids.add(pid)
                            continue
                        # Порядок колонок изменением не считается: в выгрузке он
                        # общий на весь файл, а не свой у каждого товара.
                        attrs_changed = (
                            sorted(before["attribute_value_ids"]) != sorted(attr_ids(it))
                        )
                        diff = _product_changes(
                            before, _incoming_values(it, group_id), attrs_changed
                        )
                        if diff is None:
                            continue
                        changed_ids.add(pid)
                        if set(diff["metadata"]["fields"]) != {"attributes"}:
                            to_update.append((pid, group_id, it))
                        if attrs_changed:
                            attrs_to_replace.add(pid)
                        events.append(import_event(
                            ActivityAction.RESTORED if diff["restored"] else ActivityAction.UPDATED,
                            product_id=pid,
                            company_id=company_id,
                            job=job,
                            metadata=diff["metadata"],
                        ))
                    new_ids = await self.repo.bulk_insert_import_products(conn, to_insert)
                    if to_update:
                        await self.repo.bulk_update_import_products(conn, to_update)

                    # 6. Build sku → product_id and results
                    sku_to_id: dict[str, int] = {}
                    for it in valid_items:
                        published: bool | None
                        images_unchanged: bool | None = None
                        if it.sku in existing:
                            pid = existing[it.sku]
                            status = "updated"
                            # Импорт флаг публикации у существующего не трогает.
                            before = state.get(pid)
                            published = (
                                None if before is None
                                else bool(before.get("is_published"))
                            )
                            if before is not None and it.image_urls is not None:
                                # В фиде поставщика ссылки его, а не наши: их
                                # сравниваем с адресами, с которых фото скачаны.
                                # Иначе каждое изменение фида перекачивало бы
                                # все фото каталога (миграция 192).
                                images_unchanged = it.image_urls in (
                                    before.get("image_urls"),
                                    before.get("source_image_urls"),
                                )
                        else:
                            # Новый товар пишется черновиком; опубликует его
                            # только шаг после фото (`publish_product_if_ready`).
                            published = False
                            pid = new_ids[it.sku]
                            status = "created"
                            attrs_to_replace.add(pid)
                            changed_ids.add(pid)
                        sku_to_id[it.sku] = pid
                        results[it.sku] = {
                            "status": status,
                            "product_id": pid,
                            "changed": pid in changed_ids,
                            "published": published,
                            "images_unchanged": images_unchanged,
                            "errors": [],
                        }

                    # 7. Replace attributes where they changed (two statements)
                    attr_rows: list[tuple[int, int, int]] = []
                    for it in valid_items:
                        pid = sku_to_id[it.sku]
                        if pid not in attrs_to_replace:
                            continue
                        attr_rows.extend(
                            (pid, av_id, sort_order)
                            for sort_order, av_id in enumerate(attr_ids(it))
                        )
                    await self.repo.replace_product_attributes_bulk(
                        conn,
                        [pid for pid in sku_to_id.values() if pid in attrs_to_replace],
                        attr_rows,
                    )

        except asyncpg.ForeignKeyViolationError as e:
            logger.error("FK violation в apply_batch: %s", e.detail)
            error_msg = "Категория не найдена" if "category_id" in (e.detail or "") else "Связанная запись не найдена"
            for item in products:
                if item.sku not in results:
                    results[item.sku] = {"status": "error", "product_id": None, "errors": [error_msg]}
            # Транзакция откатилась: писать в журнал то, чего в базе нет, нельзя.
            events = []

        # После коммита, а не внутри: откат батча не должен оставить в журнале
        # правки, которых не случилось.
        if events:
            await record_activity_events(self.repo.pool, events)
        return results

    async def attach_images_batch(
        self,
        company_id: int,
        images: list[dict],
        job: ImportJobRef | None = None,
    ) -> list[int]:
        """Attach images to products and publish only when import criteria pass.

        В журнал идут замена набора фото и включённая публикация, но только у
        товаров, которые существовали до прогона (`new_product` = False): первые
        фото нового товара и его первая публикация — часть его создания, а итог
        по созданным один, в отчёте о задаче.

        Возвращает id товаров, у которых что-то из этого случилось, — у них
        поменялся документ в поиске, и импортёр переиндексирует их в конце задачи.
        """
        events: list[dict[str, Any]] = []
        changed: list[int] = []
        async with self.repo.pool.acquire() as conn:
            async with conn.transaction():
                for item in images:
                    replaced = await self.repo.attach_images(
                        conn, item["product_id"], item["image_urls"], False,
                        company_id=company_id,
                        thumbnail_urls=item.get("thumbnail_urls"),
                        source_urls=item.get("source_urls"),
                    )
                    result = await self._publish_product_if_ready_in_tx(
                        conn,
                        company_id=company_id,
                        product_id=item["product_id"],
                        publish_after_upload=item["publish"],
                    )
                    if replaced or result["flipped"]:
                        changed.append(item["product_id"])
                    if item.get("new_product"):
                        continue
                    if replaced:
                        events.append(import_event(
                            ActivityAction.IMAGE_ADDED,
                            product_id=item["product_id"],
                            company_id=company_id,
                            job=job,
                            metadata={"images": len(item["image_urls"])},
                        ))
                    if result["flipped"]:
                        events.append(import_event(
                            ActivityAction.PUBLISHED,
                            product_id=item["product_id"],
                            company_id=company_id,
                            job=job,
                            metadata={},
                        ))
        if events:
            await record_activity_events(self.repo.pool, events)
        return changed

    async def _publish_product_if_ready_in_tx(
        self,
        conn: asyncpg.Connection,
        *,
        company_id: int,
        product_id: int,
        publish_after_upload: bool,
    ) -> dict:
        readiness = await self.repo.get_publish_readiness(product_id, conn=conn)
        decision = evaluate_product_publish_readiness(
            readiness,
            publish_after_upload=publish_after_upload,
            expected_company_id=company_id,
        )
        flipped = False
        if decision.can_publish:
            flipped = bool(await self.repo.mark_product_published(conn, product_id))
        return {
            "product_id": product_id,
            "published": decision.can_publish,
            "reasons": decision.reasons,
            # Не часть ответа ручки: включил ли публикацию именно этот вызов.
            "flipped": flipped,
        }

    async def publish_product_if_ready(
        self,
        company_id: int,
        product_id: int,
        publish_after_upload: bool,
        job: ImportJobRef | None = None,
        new_product: bool = False,
    ) -> dict:
        async with self.repo.pool.acquire() as conn:
            async with conn.transaction():
                result = await self._publish_product_if_ready_in_tx(
                    conn,
                    company_id=company_id,
                    product_id=product_id,
                    publish_after_upload=publish_after_upload,
                )
        flipped = result.pop("flipped")
        result["changed"] = flipped
        if flipped and not new_product:
            await record_activity_events(self.repo.pool, [import_event(
                ActivityAction.PUBLISHED,
                product_id=product_id,
                company_id=company_id,
                job=job,
                metadata={},
            )])
        return result

    async def report_job(self, report: ImportJobReport) -> None:
        """Итог прогона — одна запись на задачу.

        Отсюда, а не из finalize: finalize зовут не всегда (`delete_missing`
        выключен, набор артикулов признан ненадёжным), а итог нужен у каждого
        прогона, включая неудачный.
        """
        job_id = str(report.job_id)
        counts = await count_job_events(self.repo.pool, report.company_id, job_id)
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.IMPORT_FINISHED,
            entity_type=ActivityEntity.IMPORT,
            company_id=report.company_id,
            actor_kind=ActivityActorKind.SERVICE,
            actor_label=IMPORTER_LABEL,
            source=ActivitySource.IMPORT,
            metadata={
                "job_id": job_id,
                "feed_source_id": _str_or_none(report.feed_source_id),
                "status": report.status,
                "created": report.created,
                "changed": counts.get(ActivityAction.UPDATED, 0),
                "restored": counts.get(ActivityAction.RESTORED, 0),
                "deleted": report.deleted,
                "errors": report.errors,
                "pending_category": report.pending_category,
            },
        )

    async def finalize(
        self,
        company_id: int,
        all_skus: list[str],
        delete_missing: bool,
        job: ImportJobRef | None = None,
    ) -> dict:
        deleted: list[dict] = []
        if delete_missing:
            if not all_skus:
                raise ValueError("all_skus не может быть пустым при delete_missing=True")
            deleted = await self.repo.delete_missing_products(company_id, all_skus)
        deleted_groups = await self.repo.delete_empty_groups(company_id)
        # Каждый скрытый товар — своё событие: «куда делся товар» спрашивают про
        # конкретный товар, и ответ должен лежать в его истории. Скрытие — это
        # и есть изменение, в отличие от создания, которое идёт одним итогом.
        if deleted:
            await record_activity_events(self.repo.pool, [
                import_event(
                    ActivityAction.DELETED,
                    product_id=row["product_id"],
                    company_id=company_id,
                    job=job,
                    metadata={"sku": row.get("sku")},
                )
                for row in deleted
            ])
        if job is None or job.job_id is None:
            # Импортёр старой версии отчёта о задаче не шлёт. Пока он не выкачен,
            # итог остаётся здесь, иначе журнал на это время ослепнет. Убрать
            # вместе с поддержкой запросов без job_id.
            await record_user_activity(
                self.repo.pool,
                action=ActivityAction.IMPORT_FINISHED,
                entity_type=ActivityEntity.IMPORT,
                company_id=company_id,
                actor_kind=ActivityActorKind.SERVICE,
                actor_label=IMPORTER_LABEL,
                source=ActivitySource.IMPORT,
                metadata={
                    "delete_missing": delete_missing,
                    "deleted_products": len(deleted),
                    "deleted_groups": deleted_groups,
                    "skus": len(all_skus),
                },
            )
        # Слой фильтров компании (NEC-634): пары поставщика могли смениться.
        schedule_company(self.repo.pool, company_id)
        return {
            "deleted_products": len(deleted),
            "deleted_groups": deleted_groups,
            "resync_queued": True,
            "deleted": deleted,
        }
