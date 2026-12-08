"""filter_by / sort_by поиска товаров — те же выражения, что строит приложение
(ProductTypesenseQueryBuilder), только на сервере.

Публичность добавляется всегда и первой: сервер ищет ключом без scoped-фильтра,
так что это единственная граница между выдачей и неопубликованным.
"""
from __future__ import annotations

from decimal import Decimal

from app.models.product_search import ProductSearchRequest, ProductSearchSort, is_numeric_field

_PUBLIC = ("is_public:true", "is_published:true")

_SORT_BY = {
    ProductSearchSort.RELEVANCE: None,
    ProductSearchSort.NEWEST: "created_at:desc,_text_match:desc",
    ProductSearchSort.PRICE_ASC: "price:asc,_text_match:desc",
    ProductSearchSort.PRICE_DESC: "price:desc,_text_match:desc",
}


def normalize_query(q: str) -> str:
    normalized = q.strip().lower()
    return normalized or "*"


def build_sort_by(sort: ProductSearchSort) -> str | None:
    return _SORT_BY[sort]


def city_filter(city_id: int) -> str:
    """Доступно в городе: работает в нём или по всей России.

    Одна формула для товаров и компаний — у товара город и `is_nationwide`
    берутся от его компании, так что условие отвечает на один и тот же вопрос.
    """
    return f"(city_ids:=[{city_id}] || is_nationwide:true)"


def build_filter_by(
    req: ProductSearchRequest,
    known_fields: frozenset[str] | None = None,
    *,
    exclude: str | None = None,
) -> str:
    """filter_by запроса.

    known_fields — поля `f_*`/`fn_*`, которые есть в схеме коллекции. Фильтр по
    полю, которого Typesense не знает, валит весь запрос («Could not find a
    filter field»), а по смыслу он значит «ни у одного товара нет такого
    значения» — поэтому вместо него ставится заведомо ложное условие и выдача
    честно пустая. None — не проверять (все поля считаются известными).

    exclude — поле, условие которого не ставится: так считаются фасеты по уже
    выбранной характеристике, чтобы в шторке не пропали остальные её значения.
    """
    parts = list(_PUBLIC)
    if req.city_id is not None:
        parts.append(city_filter(req.city_id))
    if req.category_ids:
        parts.append(f"category_ids:=[{','.join(map(str, req.category_ids))}]")
    else:
        _add_exact(parts, "category_name", req.category_names)
    if req.discount:
        parts.append("has_discount:true")
    if req.min_price is not None:
        parts.append(f"price:>={req.min_price}")
    if req.max_price is not None:
        parts.append(f"price:<={req.max_price}")
    _add_exact(parts, "brand", req.brands)
    if req.is_custom is not None:
        parts.append(f"is_custom:={'true' if req.is_custom else 'false'}")
    for attr in req.attributes:
        if attr.field == exclude:
            continue
        if known_fields is not None and attr.field not in known_fields:
            parts.append(_NOTHING)
        elif is_numeric_field(attr.field):
            parts.append(_range(attr.field, attr.min, attr.max))
        else:
            _add_exact(parts, attr.field, attr.values)
    return " && ".join(parts)


# Вместе с is_public:true из _PUBLIC не выполняется ни для одного товара.
_NOTHING = "is_public:false"


def _range(field: str, low: float | None, high: float | None) -> str:
    if low is not None and high is not None:
        return f"{field}:[{_number(low)}..{_number(high)}]"
    if low is not None:
        return f"{field}:>={_number(low)}"
    return f"{field}:<={_number(high)}"


def _number(value: float) -> str:
    # Без экспоненты и хвостовых нулей: 150.0 → «150», 1e-05 → «0.00001».
    text = format(Decimal(repr(value)).normalize(), "f")
    return "0" if text == "-0" else text


def _add_exact(parts: list[str], field: str, values: list[str]) -> None:
    cleaned = list(dict.fromkeys(filter(None, (_clean(v) for v in values))))
    if not cleaned:
        return
    terms = [f"{field}:=`{v}`" for v in cleaned]
    parts.append(terms[0] if len(terms) == 1 else f"({' || '.join(terms)})")


def _clean(value: str) -> str:
    # Значение идёт в обратных кавычках. Кавычка внутри закрыла бы строку, и
    # значение продолжило бы выражение своими условиями (`|| is_public:false`).
    # Экранировать её нечем: `\`` Typesense не понимает (на проде — «unbalanced
    # parentheses»). Поэтому кавычки и слэши выбрасываются: в брендах и
    # категориях их не бывает.
    return value.replace("`", "").replace("\\", "").strip()
