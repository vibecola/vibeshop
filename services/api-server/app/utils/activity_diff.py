"""Что именно изменилось — в виде, пригодном для JSONB и для чтения человеком.

Две половины ответа, и они разной цены:

* `fields` — какие поля трогали. Дёшево, есть всегда, по нему отвечает вопрос
  «правили карточку или только фото».
* `changes` — старое и новое значение, но ТОЛЬКО по белому списку. На вопрос
  «кто снял компанию с публикации и что было до этого» отвечает именно он.

Почему не полный дифф всех значений: в `changes` попали бы блоки статей и
описания товаров, то есть половина базы второй копией внутри JSONB, плюс
персональные данные — и журнал пришлось бы чистить по ретеншену и закрывать
строже, чем «админ». Белый список держит событие в пределах строчки лога и
состоит из полей, по которым приходят жалобы: публикация, проверка, цена,
остаток, статус, приоритет, категория, владелец, e-mail.

Значения нормализуются: `Decimal` и `datetime` в JSONB не сериализуются, а
длинная строка в журнале бесполезна — сравнивать её глазами всё равно никто не
станет, поэтому она усекается до `_MAX_LEN`.
"""
from collections.abc import Mapping
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Any

from app.models.activity import ActivityEntity

# Длиннее — усекается с многоточием. 200 символов хватает, чтобы узнать
# название и увидеть, что изменилось начало строки.
_MAX_LEN = 200

# Поля, значения которых попадают в журнал для любой сущности.
_COMMON_TRACKED = frozenset({
    "is_published",
    "is_verified",
    "is_active",
    "status",
    "deleted_at",
    "priority_rank",
    "sort_order",
})

# Поля сверх общих — по сущностям. Ключ отсутствует → только общий набор.
_ENTITY_TRACKED: dict[str, frozenset[str]] = {
    ActivityEntity.PRODUCT: frozenset({
        "price", "old_price", "quantity", "unit", "category_id", "product_group_id", "sku",
    }),
    ActivityEntity.PRODUCT_GROUP: frozenset({"category_id", "source_category_norm"}),
    ActivityEntity.COMPANY: frozenset({
        "name", "is_nationwide", "order_email_notifications", "user_id",
    }),
    ActivityEntity.SPECIALIST: frozenset({"name", "user_id", "availability_status", "busy_until"}),
    ActivityEntity.PROJECT: frozenset({"is_idea", "project_type", "specialist_id"}),
    ActivityEntity.ARTICLE: frozenset({"specialist_id", "author_name", "created_by_admin"}),
    ActivityEntity.VIDEO_POST: frozenset({"author_type", "author_id", "progress_percent"}),
    ActivityEntity.CATEGORY: frozenset({"parent_id", "name", "is_verified"}),
    ActivityEntity.USER: frozenset({"email", "user_type", "role"}),
    ActivityEntity.ACCOUNT: frozenset({"email", "user_type", "role"}),
    ActivityEntity.ORDER: frozenset({"total_amount", "company_id"}),
    ActivityEntity.SETTINGS: frozenset(),  # у настроек белый список — все поля, см. ниже
}

# Сущности, у которых значимо каждое поле: это и есть настройка, а не объект с
# содержимым. Белый список для них не нужен — нечему утекать.
_FULLY_TRACKED = frozenset({
    ActivityEntity.SETTINGS,
    ActivityEntity.TYPESENSE,
    ActivityEntity.ROOM,
    ActivityEntity.COMPANY_DISCOUNT,
})


def tracked_fields(entity: str) -> frozenset[str]:
    return _COMMON_TRACKED | _ENTITY_TRACKED.get(entity, frozenset())


def normalize_value(value: Any) -> Any:
    """Привести значение к тому, что переживёт json.dumps и чтение глазами."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Decimal):
        # float здесь безопасен: значение едет в журнал для чтения, а не в расчёт
        return float(value)
    if isinstance(value, Enum):
        return normalize_value(value.value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (list, tuple, set, frozenset)):
        return f"{len(value)} элем." if len(value) > 10 else [normalize_value(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): normalize_value(v) for k, v in list(value.items())[:10]}
    text = str(value)
    return text if len(text) <= _MAX_LEN else text[:_MAX_LEN] + "…"


def build_changes(
    after: Mapping[str, Any] | None,
    *,
    entity: str,
    before: Mapping[str, Any] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Собрать `metadata` для события изменения.

    `after` — то, что пришло в запросе (частичный дамп: в нём только
    присланные поля). `before` — состояние до, если сервис его уже читал; без
    него остаётся только список полей, потому что «изменилось» от «прислали
    то же самое» не отличить.
    """
    after = after or {}
    allowed = frozenset(after) if entity in _FULLY_TRACKED else tracked_fields(entity)

    if before is None:
        fields = sorted(after)
        changes = {}
    else:
        fields = sorted(k for k in after if _differs(before.get(k), after[k]))
        changes = {
            k: [normalize_value(before.get(k)), normalize_value(after[k])]
            for k in fields
            if k in allowed
        }

    metadata: dict[str, Any] = {"fields": fields}
    if changes:
        metadata["changes"] = changes
    if extra:
        metadata.update({k: normalize_value(v) for k, v in extra.items()})
    return metadata


def _differs(before: Any, after: Any) -> bool:
    """Сравнение после нормализации: из БД приходит Decimal('10.00'), из
    запроса — 10.0, и побайтовое сравнение объявило бы изменением каждое
    сохранение формы без правок."""
    return normalize_value(before) != normalize_value(after)
