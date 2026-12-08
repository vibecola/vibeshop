"""Балл заполненности проекта, 0..100.

Чистая арифметика над фактами (длина описания, число фото, атрибутов, …) —
ни БД, ни сети, чтобы формулу можно было проверить таблицей входов. Веса
подобраны под распределение прода на 2026-09-10: у 117 из 150 дизайн-проектов
нет атрибутов, ни у одного нет товаров, зато фото в среднем 10 и описание
около 500 знаков. Потолки обязательны: пятьдесят фотографий не должны давать
больше, чем разумно оформленная галерея.

QUALITY_VERSION поднимается при любом изменении весов: ночной полный пересчёт
(loops.refresh_project_quality) безусловно переписывает все строки, а не
только со старой версией, поэтому в базе никогда не лежат баллы, посчитанные
двумя разными формулами.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.models.feed import ProjectFacts
from app.repositories.feed import FeedRepository
from app.utils.logging import get_logger

logger = get_logger("feed.quality")

QUALITY_VERSION = 1

_DESCRIPTION_MIN = 50
_DESCRIPTION_FULL = 600
_DESCRIPTION_MAX = 30.0
_IMAGE_POINTS = (0, 7, 11, 15, 19, 22, 25)  # индекс = число фото, дальше потолок
_ATTRIBUTE_POINT = 5.0
_ATTRIBUTE_MAX = 20.0
_TECHNOLOGY_POINTS = 10.0
_PLAN_POINTS = 5.0
_PRODUCT_POINTS = (0, 4, 7, 10)


@dataclass(frozen=True)
class QualityResult:
    score: float
    breakdown: dict[str, float]
    version: int


def description_points(
    n: int,
    maximum: float = _DESCRIPTION_MAX,
    *,
    minimum: int = _DESCRIPTION_MIN,
    full: int = _DESCRIPTION_FULL,
) -> float:
    """Логарифмическая кривая: до `minimum` — ноль, к `full` — потолок.

    Публичная: ту же кривую считает заполненность товара
    (services/feed/product_quality.py), а две копии логарифма рано или поздно
    разъехались бы. Пороги — параметры, потому что у поля «О товаре» лимит 400
    символов, и порог 600 оно не достигло бы никогда.
    """
    if n <= minimum:
        return 0.0
    if n >= full:
        return maximum
    share = math.log(n / minimum) / math.log(full / minimum)
    return round(maximum * share, 2)


def capped(table: tuple[int, ...], n: int) -> float:
    """Баллы по таблице «индекс = количество», дальше потолок."""
    return float(table[min(max(n, 0), len(table) - 1)])


def project_quality(facts: ProjectFacts) -> QualityResult:
    breakdown = {
        "description": description_points(facts.description_len),
        "images": capped(_IMAGE_POINTS, facts.image_count),
        "attributes": min(_ATTRIBUTE_MAX, _ATTRIBUTE_POINT * max(facts.attribute_count, 0)),
        "technologies": _TECHNOLOGY_POINTS if facts.technology_count > 0 else 0.0,
        "plans": _PLAN_POINTS if facts.plan_count > 0 else 0.0,
        "products": capped(_PRODUCT_POINTS, facts.product_count),
    }
    score = round(sum(breakdown.values()), 2)
    return QualityResult(score=score, breakdown=breakdown, version=QUALITY_VERSION)


async def recompute_project_quality(pool, project_id: int) -> None:
    """Пересчитать и записать балл одного проекта. Вызывается из ProjectsService
    после каждой правки (fire-and-forget через sync.schedule) — ошибки не должны
    ломать бизнес-операцию, поэтому только логируются."""
    repo = FeedRepository(pool)
    try:
        facts = await repo.get_project_facts(project_id)
        if facts is None:
            return
        result = project_quality(facts)
        await repo.upsert_quality("project", project_id, result.score, result.breakdown, result.version)
    except Exception as e:  # фоновая задача, см. докстринг
        logger.warning(
            "Лента: не удалось пересчитать заполненность проекта %s: %s", project_id, e
        )
