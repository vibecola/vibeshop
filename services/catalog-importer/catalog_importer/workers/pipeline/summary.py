from __future__ import annotations

from typing import Any

from catalog_importer.importers.xlsx.product_row import ParseIssue
from catalog_importer.workers.pipeline.parse_reasons import (
    list_parse_issues,
    summarize_parse_errors,
)

_VALIDATE_SUCCESS_STATUSES = {"ok", "will_draft_pending_category"}


def blocking_issues(parse_errors: list[ParseIssue | str]) -> list[ParseIssue | str]:
    """Отказы без предупреждений.

    Строка-предупреждение лежит и в `rows`, и в `parse_errors`, поэтому её
    нельзя ни складывать с `rows` (получится товар, посчитанный дважды), ни
    считать в отказах. Легаси-строки без кода считаем отказами: раньше их
    другими и не было.
    """
    return [
        error
        for error in parse_errors
        if not isinstance(error, ParseIssue) or error.blocking
    ]


def _product_issues(upsert_results: dict[str, dict]) -> list[dict]:
    return [
        {"sku": sku, "errors": item.get("errors", [])}
        for sku, item in upsert_results.items()
        if item.get("status") == "error"
    ]


def _count_status(upsert_results: dict[str, dict], status: str) -> int:
    return sum(1 for item in upsert_results.values() if item.get("status") == status)


def _validate_successful_skus(upsert_results: dict[str, dict]) -> set[str]:
    return {
        sku
        for sku, item in upsert_results.items()
        if item.get("status") in _VALIDATE_SUCCESS_STATUSES
    }


def _base(
    *,
    total_rows: int,
    parsed_rows: int,
    parse_errors: list[ParseIssue | str],
    upsert_results: dict[str, dict],
    category_issues: list[dict],
    skipped_pending_category: int,
    no_category: int,
) -> dict[str, Any]:
    prod_issues = _product_issues(upsert_results)
    issue_rows, issues_truncated = list_parse_issues(list(parse_errors))
    blocking = blocking_issues(parse_errors)
    return {
        "total_rows": total_rows,
        "parsed_rows": parsed_rows,
        # Строкой, а не объектом: `stats.parse_errors` читают оба фронта как
        # `string[]` (`db-load.js`, `lib/catalog-import.ts`) и печатают как
        # есть. Код едет рядом, в `parse_reasons`, где у элемента уже есть
        # форма словаря и новое поле ничего не ломает.
        "parse_errors": [str(error) for error in parse_errors],
        # Сгруппированная причина отказов — здесь, а не только в ветке «не
        # разобралось ничего». Главный случай, ради которого это писалось,
        # ЧАСТИЧНЫЙ: 144 товара из 223 без цены, 79 загрузились. Такой импорт
        # идёт штатным путём, и до карточки причина не доезжала как раз тогда,
        # когда компания ещё может что-то исправить.
        # ВСЕ причины, а не две. Предел в две штуки — размер плашки в карточке
        # фида, и обрезать по нему отчёт значит спрятать третью беду от
        # единственного, кто может её починить. Причин единицы, места они не
        # занимают; экран сам решает, сколько показать сразу.
        "parse_reasons": summarize_parse_errors(list(parse_errors), limit=None),
        # Построчно и объектами: экрану разбора нужно не число, а КАКИЕ именно
        # товары. Список ограничен, и обрезание видно рядом.
        "parse_issues": issue_rows,
        "parse_issues_truncated": issues_truncated,
        # Ожидающие маппинга категории — НЕ ошибка (пользователь их сопоставит),
        # поэтому они не входят в error_count. category_issues — список
        # {"raw","norm","count"} по каждой ожидающей категории.
        "category_issues": list(category_issues),
        "product_issues": prod_issues,
        "skipped_pending_category": skipped_pending_category,
        "no_category": no_category,
        # Только то, из-за чего товара НЕТ в каталоге. Предупреждения считаются
        # отдельно: товар с кривым `priceold` записан, и «2 товара не
        # загрузились» под каталогом, где не загрузился один, — это не
        # округление, а неверный ответ на главный вопрос экрана.
        "error_count": len(blocking) + len(prod_issues),
        "warning_count": len(parse_errors) - len(blocking),
    }


def count_changed(upsert_results: dict[str, dict]) -> int:
    """Сколько существующих товаров правда поменялось.

    `updated` api-server отдаёт каждому уже бывшему товару, и «Обновлено: 1» над
    файлом, загруженным второй раз без правок, неправда. `changed` отсутствует у
    старого api-server — тогда считаем, как раньше, каждый.
    """
    return sum(
        1
        for item in upsert_results.values()
        if item.get("status") == "updated" and item.get("changed") is not False
    )


def count_drafts(
    sent: list[tuple[Any, int | None, str]],
    upsert_results: dict[str, dict],
    *,
    new_skus: set[str] | None = None,
) -> dict[str, int]:
    """Сколько записанных товаров остались черновиками — и почему.

    Новый товар импорт пишет черновиком, опубликовать его может только шаг
    после фото; существующему импорт флаг не меняет. Поэтому причин две, и обе
    видны компании в её же выгрузке:

      * `publish_off` — в выгрузке товар отмечен как неопубликованный;
      * `no_photos`  — публиковать просили, но ссылок на фото нет, и
        публиковать нечего.

    Товар с фото сюда не считается: его судьбу решат фото, а упавшие фото
    отчёт показывает отдельно. `categorized` — сколько из черновиков уже с
    категорией: во вкладке «Черновики» кабинета видны только они, остальные
    лежат в «Ждут категории».

    `new_skus` — для проверки перед записью: api-server тогда ничего не пишет и
    о публикации не знает, достоверно черновиками будут только новые товары.
    """
    counts = {"no_photos": 0, "publish_off": 0, "categorized": 0}
    for row, category_id, _norm in sent:
        item = upsert_results.get(row.sku) or {}
        if new_skus is not None:
            if item.get("status") not in _VALIDATE_SUCCESS_STATUSES or row.sku not in new_skus:
                continue
        else:
            status = item.get("status")
            if status not in ("created", "updated"):
                continue
            published = item.get("published")
            if published is None:
                # api-server без поля: достоверен только новый товар.
                if status != "created":
                    continue
                published = False
            if published:
                continue
        if not row.is_published:
            counts["publish_off"] += 1
        elif not row.image_urls:
            counts["no_photos"] += 1
        else:
            continue
        if category_id is not None:
            counts["categorized"] += 1
    return counts


def build_parse_failure_summary(
    *,
    parse_errors: list[ParseIssue | str],
) -> dict[str, Any]:
    """Отчёт, когда не разобралась НИ ОДНА строка.

    Раньше эту ветку каждая фаза собирала себе сама, словарём по месту, и обе
    копии отстали: полного списка причин и построчных объектов там не
    появилось. То есть на самом тяжёлом случае — когда каталог не приехал
    вовсе — экран разбора остался бы пустым, а именно там он и нужен.
    """
    issue_rows, issues_truncated = list_parse_issues(list(parse_errors))
    return {
        "total_rows": len(parse_errors),
        "parsed_rows": 0,
        # Строкой: `stats` уезжает в JSON задачи, а ParseIssue туда не
        # сериализуется. Оба фронта и так читают это как `string[]`.
        "parse_errors": [str(error) for error in parse_errors],
        "parse_reasons": summarize_parse_errors(list(parse_errors), limit=None),
        "parse_issues": issue_rows,
        "parse_issues_truncated": issues_truncated,
        "warning_count": 0,
        "category_issues": [],
        "product_issues": [],
        "created": 0,
        "updated": 0,
        "skipped_pending_category": 0,
        "no_category": 0,
        "error_count": len(parse_errors),
    }


def build_validate_summary(
    *,
    total_rows,
    parsed_rows,
    parse_errors,
    upsert_results,
    category_issues,
    skipped_pending_category,
    no_category,
    existing_skus=None,
    deletable_count=0,
) -> dict[str, Any]:
    summary = _base(
        total_rows=total_rows,
        parsed_rows=parsed_rows,
        parse_errors=parse_errors,
        upsert_results=upsert_results,
        category_issues=category_issues,
        skipped_pending_category=skipped_pending_category,
        no_category=no_category,
    )
    existing = set(existing_skus or [])
    successful = _validate_successful_skus(upsert_results)
    summary["created"] = len(successful - existing)
    summary["updated"] = len(successful & existing)
    # Превью изменений для пользователя перед apply: создастся / обновится / удалится.
    summary["preview"] = {
        "new": summary["created"],
        "update": summary["updated"],
        "delete": int(deletable_count or 0),
    }
    return summary


def build_apply_summary(
    *,
    total_rows,
    parsed_rows,
    parse_errors,
    upsert_results,
    category_issues,
    skipped_pending_category,
    no_category,
) -> dict[str, Any]:
    summary = _base(
        total_rows=total_rows,
        parsed_rows=parsed_rows,
        parse_errors=parse_errors,
        upsert_results=upsert_results,
        category_issues=category_issues,
        skipped_pending_category=skipped_pending_category,
        no_category=no_category,
    )
    summary["created"] = _count_status(upsert_results, "created")
    summary["updated"] = _count_status(upsert_results, "updated")
    summary["changed"] = count_changed(upsert_results)
    return summary
