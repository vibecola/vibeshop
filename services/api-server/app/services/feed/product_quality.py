"""Балл заполненности карточки товара, 0..100.

Чистая арифметика над фактами — ни БД, ни сети, чтобы формулу можно было
проверить таблицей входов.

Веса поставлены по распределению прода на 2026-09-10 (14 183 публичных
товара), а не по вкусу: описание пустое у 37% товаров и фотография ровно одна
у 45% — это два самых сильных делителя, поэтому у них по 30 баллов.
Характеристики приезжают из прайс-листа и есть у 85% товаров больше пяти:
вес маленький, смысл — наказать те 824 карточки, где их нет вовсе. Бренда нет
у трети. Блоки «о товаре» / «комплектация» / «гарантия» заполнены у 805 / 206
/ 8 товаров: тот, кто их пишет, это заслуживает. Цена есть у всех, кроме
одного, но её отсутствие для плитки фатально.

Карточка «название, одно фото, цена» с характеристиками из прайса набирает 32,
без характеристик 17, полностью заполненная — 100.

Текст карточки считается так, как его видит покупатель (версия 2). Приложение
(buildshop-app, detail_blocks_mapper._buildDescriptionBlocks) выводит либо
новые блоки — «О товаре», «Комплектация», «Гарантия», «Дополнительная
информация», — либо, если все четыре пусты, старое description; вместе
никогда. Версия 1 засчитывала оба, и 4 397 товаров на проде (2026-09-14)
получали до 30 баллов за описание, которого на экране нет — у 3 798 из них его
скрывала не «О товаре», а комплектация или гарантия. Поэтому:

  - хоть одно новое поле непустое → слот «description» (до 30) наполняет
    длина «О товаре» по той же кривой, но под лимит поля 400: от 40 символов
    ноль, к 300 — потолок (средняя на проде 110 — около 15 баллов);
  - все четыре пусты → слот наполняет description, как раньше (50 → 600).

Блоки «О товаре» / «Комплектация» / «Гарантия» дают свои 4 / 3 / 3 только в
новом формате, поэтому старая карточка упирается в 90, а сотня достижима
только в новой.

extra_info баллов не даёт (на проде он пуст у всех), но участвует в выборе
режима: заполненный, он тоже скрывает старое описание.

PRODUCT_QUALITY_VERSION поднимается при любом изменении весов: суточный проход
безусловно переписывает все строки, поэтому в базе никогда не лежат баллы,
посчитанные двумя разными формулами. Нумерация своя, отдельная от
QUALITY_VERSION проектов: формулы разные и меняться будут независимо.
"""
from __future__ import annotations

from app.models.feed_products import ProductFacts
from app.repositories.feed_products import ProductFeedRepository
from app.services.feed.quality import QualityResult, capped, description_points
from app.utils.logging import get_logger

logger = get_logger("feed.product_quality")

PRODUCT_QUALITY_VERSION = 2

_DESCRIPTION_MAX = 30.0
# Кривая «О товаре» в слоте описания: порог тот же, что у блока, потолок ниже
# лимита поля (400), чтобы полный балл был достижим без упора в лимит.
_ABOUT_TEXT_MIN = 40
_ABOUT_TEXT_FULL = 300
_IMAGE_POINTS = (0, 12, 20, 25, 28, 30)  # индекс = число фото, дальше потолок
_ATTRIBUTE_POINT = 3.0
_ATTRIBUTE_MAX = 15.0
_BRAND_POINTS = 10.0
_ABOUT_POINTS = 4.0
_EQUIPMENT_POINTS = 3.0
_WARRANTY_POINTS = 3.0
_PRICE_POINTS = 5.0
# Блок считается заполненным от 40 символов, иначе точка в поле давала бы баллы.
_BLOCK_MIN = 40

# Максимум каждой составляющей — в том же порядке, в котором их складывает
# product_quality. Экран админки показывает «12 из 30» и не держит у себя
# второй копии весов: разойдясь, копия врала бы ровно после смены формулы.
PRODUCT_QUALITY_MAXES: dict[str, float] = {
    "images": float(_IMAGE_POINTS[-1]),
    "description": _DESCRIPTION_MAX,
    "attributes": _ATTRIBUTE_MAX,
    "brand": _BRAND_POINTS,
    "about": _ABOUT_POINTS,
    "equipment": _EQUIPMENT_POINTS,
    "warranty": _WARRANTY_POINTS,
    "price": _PRICE_POINTS,
}

# Сколько стоит ровно одно фото. Обзор каталога считает «одно фото или ни
# одного» по разбору балла, и порог обязан идти отсюда, а не числом в SQL.
PRODUCT_ONE_IMAGE_POINTS = float(_IMAGE_POINTS[1])


def text_source(facts: ProductFacts) -> str:
    """Какой текст покупатель видит в карточке: `blocks` (новые блоки) или `description`.

    Отдельной функцией, потому что тот же ответ нужен экрану админки, который
    объясняет балл: «засчитано „О товаре“, описание скрыто». Своя копия правила
    там разошлась бы с этой ровно на следующей версии формулы.
    """
    new_format = any(n > 0 for n in (facts.about_len, facts.equipment_len, facts.warranty_len,
                                     facts.extra_info_len))
    return "blocks" if new_format else "description"


def _shown_text_points(facts: ProductFacts) -> float:
    """Баллы за текст, который приложение показывает вместо описания (см. докстринг модуля)."""
    if text_source(facts) == "blocks":
        return description_points(facts.about_len, _DESCRIPTION_MAX,
                                  minimum=_ABOUT_TEXT_MIN, full=_ABOUT_TEXT_FULL)
    return description_points(facts.description_len, _DESCRIPTION_MAX)


def product_quality(facts: ProductFacts) -> QualityResult:
    breakdown = {
        "images": capped(_IMAGE_POINTS, facts.image_count),
        "description": _shown_text_points(facts),
        "attributes": min(_ATTRIBUTE_MAX, _ATTRIBUTE_POINT * max(facts.attribute_count, 0)),
        "brand": _BRAND_POINTS if facts.has_brand else 0.0,
        "about": _ABOUT_POINTS if facts.about_len >= _BLOCK_MIN else 0.0,
        "equipment": _EQUIPMENT_POINTS if facts.equipment_len >= _BLOCK_MIN else 0.0,
        "warranty": _WARRANTY_POINTS if facts.warranty_len >= _BLOCK_MIN else 0.0,
        "price": _PRICE_POINTS if facts.has_price else 0.0,
    }
    score = round(sum(breakdown.values()), 2)
    return QualityResult(score=score, breakdown=breakdown, version=PRODUCT_QUALITY_VERSION)


async def recompute_product_quality(pool, product_id: int) -> None:
    """Пересчитать и записать балл одного товара.

    Вызывается из ProductService после каждой правки карточки (fire-and-forget):
    ошибки не должны ломать бизнес-операцию, поэтому только логируются. Массовые
    пути (импорт прайс-листа, суточный проход) сюда не ходят — у них пакетный
    пересчёт в services/feed/loops.py, иначе finalize импорта создавал бы
    девятнадцать тысяч задач.
    """
    repo = ProductFeedRepository(pool)
    try:
        facts = await repo.get_product_facts(product_id)
        if facts is None:
            return
        result = product_quality(facts)
        await repo.upsert_quality("product", product_id, result.score, result.breakdown, result.version)
    except Exception as e:  # фоновая задача, см. докстринг
        logger.warning("Лента: не удалось пересчитать заполненность товара %s: %s", product_id, e)
