from __future__ import annotations

from dataclasses import dataclass

import asyncpg

from catalog_importer.importers.common.category_path import normalize_path
from catalog_importer.importers.xlsx import ProductRow
from catalog_importer.services import category_mappings

# Сколько имён товаров запоминать под ожидающим путём и до какой длины резать.
# Пять — чтобы по «Прочее > Разное» было видно, что там за товары, и при этом
# строка маппинга не превратилась в копию куска фида.
PENDING_SAMPLE_LIMIT = 5
PENDING_SAMPLE_NAME_MAX = 120


def row_category_norm(row: ProductRow) -> str | None:
    """Нормализованный полный путь категории строки или None, если пути нет.

    `None`, если путь пустой ИЛИ нормализуется в пустую строку (например только
    пробелы/разделители) — иначе пустой norm просочился бы в pending мусорной
    записью. Не полагаемся на upstream-инвариант парсеров.
    """
    if not row.category_source:
        return None
    return normalize_path(row.category_source) or None


@dataclass(frozen=True, slots=True)
class CategoryResolution:
    """Результат локального резолва категорий строк по нормализованному пути.

    - `mapped`: строки с найденной целевой категорией `(row, target_category_id)`.
    - `pending_entries`: `(norm, raw)` по одному на каждый различный ожидающий путь
      (raw — первый встреченный, для отображения). Идут в `category_mappings` как
      pending.
    - `skipped_pending_category`: число СТРОК с ожидающей категорией. Имя сохранено
      ради совместимости (job stats, фронт) — по факту эти строки больше не
      пропускаются: они пишутся в api-server без категории (`category_id=None`) и
      ждут, пока их папку сопоставят.
    - `no_category`: число строк без пути категории вовсе.
    - `category_issues`: по одному dict на различную ожидающую категорию
      `{"raw", "norm", "count"}`, отсортировано по count desc, затем raw.
    - `pending_samples`: `{norm: [имена товаров]}`, до `PENDING_SAMPLE_LIMIT` на
      путь. Отдельно от `category_issues`: те едут в `stats` задачи, и имена
      товаров раздували бы JSON каждой задачи ради экрана, который читает
      `category_mappings`.
    - `seen_norms`: все различные пути прогона — и сопоставленные, и ожидающие.
      Идут в `category_path_sources`: какой источник какую папку приносил.
    """

    mapped: list[tuple[ProductRow, int]]
    pending_entries: list[tuple[str, str]]
    skipped_pending_category: int
    no_category: int
    category_issues: list[dict]
    pending_samples: dict[str, list[str]]
    seen_norms: list[str]
    # Всё, что уходит в api-server: сопоставленные строки с целью, ожидающие —
    # с None. norm едет у каждой: по нему сопоставление находит группу товаров.
    # Исключение — категория номером (`row.category_id`): там norm None.
    to_send: list[tuple[ProductRow, int | None, str | None]]


async def resolve_row_categories(
    pool: asyncpg.Pool,
    company_id: int,
    rows: list[ProductRow],
) -> CategoryResolution:
    """Классифицировать строки по локальному маппингу категорий компании.

    Считает норму пути каждой строки, одним запросом достаёт сопоставленные цели
    (`lookup_targets`) и раскладывает строки на mapped / pending / no_category.
    Счётчики — по строкам (норму делят 3 строки → count 3).
    """
    norms = [row_category_norm(row) for row in rows]
    unique_norms = list(dict.fromkeys(n for n in norms if n is not None))
    targets = await category_mappings.lookup_targets(pool, company_id, unique_norms)

    mapped: list[tuple[ProductRow, int]] = []
    no_category = 0
    pending_first_raw: dict[str, str] = {}
    pending_count: dict[str, int] = {}
    pending_samples: dict[str, list[str]] = {}
    to_send: list[tuple[ProductRow, int | None, str]] = []

    for row, norm in zip(rows, norms):
        if row.category_id is not None:
            # Категория указана номером — папки нет, очередь её не касается.
            # Годится ли номер, проверит api-server: справочник категорий у него.
            to_send.append((row, row.category_id, None))
            mapped.append((row, row.category_id))
            continue
        if norm is None:
            no_category += 1
            continue
        target_id = targets.get(norm)
        to_send.append((row, target_id, norm))
        if target_id is not None:
            mapped.append((row, target_id))
            continue
        # pending: категория ещё не сопоставлена — строка уже ушла в to_send выше
        # с category_id=None, здесь только засеваем путь и считаем строки
        if norm not in pending_first_raw:
            pending_first_raw[norm] = row.category_source
        pending_count[norm] = pending_count.get(norm, 0) + 1
        # Имена — только первые несколько и без повторов: у варианта товара
        # («Диван, серый» × 12 расцветок) имя одно на всю группу, и список из
        # пяти одинаковых строк не сказал бы о категории ничего.
        samples = pending_samples.setdefault(norm, [])
        name = (row.name or "").strip()
        if name and len(samples) < PENDING_SAMPLE_LIMIT:
            name = name[:PENDING_SAMPLE_NAME_MAX]
            if name not in samples:
                samples.append(name)

    pending_entries = list(pending_first_raw.items())
    skipped_pending_category = sum(pending_count.values())
    category_issues = sorted(
        (
            {"raw": pending_first_raw[norm], "norm": norm, "count": count}
            for norm, count in pending_count.items()
        ),
        key=lambda issue: (-issue["count"], issue["raw"]),
    )

    return CategoryResolution(
        mapped=mapped,
        pending_entries=pending_entries,
        skipped_pending_category=skipped_pending_category,
        no_category=no_category,
        category_issues=category_issues,
        pending_samples=pending_samples,
        seen_norms=unique_norms,
        to_send=to_send,
    )
