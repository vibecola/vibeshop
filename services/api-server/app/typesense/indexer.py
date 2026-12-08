"""Конвертеры строк PostgreSQL → документы Typesense."""
import calendar
import json
import re
from datetime import date, datetime, time

from app.config import settings
from app.typesense.transliterate import build_attr_fields, build_filter_fields, filter_field
from app.typesense.visibility import (
    article_is_public,
    catalog_is_public,
    company_is_public,
    product_is_public,
    project_is_public,
    specialist_is_public,
)
from app.utils.availability import MOSCOW, effective_availability
from app.utils.short_code import build_share_url

# Typesense по умолчанию не разбивает токены по спецсимволам, а вычищает их,
# склеивая куски («ванной/плитка» → «ваннойплитка»), поэтому разделители
# заменяются пробелами при сборке search_text.
_SEARCH_TEXT_SEPARATORS_RE = re.compile(r"[:;,/\\()|]+")
_SIZE_TOKEN_RE = re.compile(r"^\d+(?:[.,]\d+)?[xх×*]\d+(?:[.,]\d+)?$", re.IGNORECASE)
_SIZE_SEPARATOR_RE = re.compile(r"[xх×*]", re.IGNORECASE)


def _size_token_variants(token: str) -> list[str]:
    """«60*60» / «60×60» → ['60x60', '60х60']: латинское и кириллическое написание."""
    if not _SIZE_TOKEN_RE.match(token):
        return [token]
    return [
        _SIZE_SEPARATOR_RE.sub("x", token),
        _SIZE_SEPARATOR_RE.sub("х", token),
    ]


def build_product_search_text(row: dict) -> str:
    """
    Склеивает категорию (со всеми предками) и бренд в одно поисковое поле.

    Нужно для товаров с «техническими» названиями (артикул вместо описания):
    запрос «мягкая мебель» находит товар по имени родительской категории,
    даже если в name только код поставщика. Название и sku не включаются —
    по ним поиск идёт отдельными полями query_by.

    Значения характеристик (search_attributes) сюда НЕ входят: длинные
    текстовые атрибуты (инструкции по уходу/монтажу/резке) давали ложные
    совпадения («…поперёк паркетки…» ловилось по запросу «паркет»). Поиск по
    характеристикам должен идти через фильтры — см. отдельную задачу.
    """
    category_parts: list[str] = []
    ancestor_names = row.get("category_ancestor_names")
    if ancestor_names:
        category_parts.extend(str(n) for n in ancestor_names if n)
    elif row.get("parent_category_name"):
        category_parts.append(str(row["parent_category_name"]))
    if row.get("category_name"):
        category_parts.append(str(row["category_name"]))

    other_parts: list[str] = []
    if row.get("brand"):
        other_parts.append(str(row["brand"]))

    tokens: list[str] = []
    seen: set[str] = set()

    # Категория и все предки: слова добавляются без дедупа друг с другом.
    # Иначе однословный предок («Мебель») «съедал» бы то же слово внутри
    # фразы более глубокого уровня («Мягкая мебель»), разрывая узнаваемую
    # фразу — а повтор слова между уровнями категории безвреден для поиска.
    for part in category_parts:
        for token in _SEARCH_TEXT_SEPARATORS_RE.sub(" ", part).split():
            for variant in _size_token_variants(token):
                tokens.append(variant)
                seen.add(variant.lower())

    # Бренд и атрибуты: обычная дедупликация (в т.ч. против категории).
    for part in other_parts:
        for token in _SEARCH_TEXT_SEPARATORS_RE.sub(" ", part).split():
            for variant in _size_token_variants(token):
                key = variant.lower()
                if key not in seen:
                    seen.add(key)
                    tokens.append(variant)

    return " ".join(tokens)


def _to_unix(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return int(calendar.timegm(value.timetuple()))
    if isinstance(value, date):
        return int(calendar.timegm(value.timetuple()))
    return int(value)


def build_image_fields(row: dict) -> dict:
    """
    Массивы всех изображений объекта: оригиналы и превью, в порядке галереи.

    Главная картинка остаётся своим отдельным полем (image_thumbnail у товара,
    thumbnail_url у проекта) и лежит нулевым элементом — витрине, которой нужна
    одна обложка, не приходится разбирать массив.

    Пустые массивы в документ не кладутся: поля optional, а «нет ключа» и
    «пустой список» для клиента одно и то же. Значения приходят из SQL уже
    отсортированными (см. _PRODUCT_IMAGES_SQL / _PROJECT_IMAGES_SQL в sync.py) —
    здесь порядок сохраняется и отбрасываются только пустые ссылки.
    """
    fields: dict = {}
    for key in ("image_urls", "image_thumbnails"):
        urls = [str(u) for u in (row.get(key) or []) if u]
        if urls:
            fields[key] = urls
    return fields


def build_room_fields(row: dict) -> dict:
    """
    room_ids + room_rank_<id> для одной строки товара (NEC-486).

    room_rank_<id> = feed_rank × (1 + sort_order категории в этой комнате ×
    ROOM_RANK_PRIORITY_STEP) — множитель поверх уже готовой «мозаики» компаний,
    а не замена ей: товары приоритетной категории поднимаются чаще, но выдача
    комнаты остаётся перемешанной, а не разбитой на блоки по категориям (свежие
    товары непреоритетных категорий всё равно попадают в первые экраны).
    Дефолтный sort_order = 0 даёт множитель 1.0, то есть ровно прежний порядок,
    пока админ не расставил приоритеты.

    Наследует каверат feed_rank: позиция считается по компании глобально, поэтому
    у компании с очень большим ассортиментом приоритетная категория всплывает
    слабее. Ранг внутри комнаты для каждой компании отдельно — это окно на
    комнату в каждом sync-запросе, сознательно не делаем.

    row.room_priorities — jsonb {room_id: sort_order}; при его отсутствии
    (старый вызывающий код) остаётся прежнее поведение с row.room_ids и без рангов.
    """
    priorities = row.get("room_priorities")
    if isinstance(priorities, str):
        priorities = json.loads(priorities)

    if not priorities:
        room_ids = row.get("room_ids")
        return {"room_ids": [int(r) for r in room_ids]} if room_ids else {}

    # feed_rank нет только у вызывающих, которые его не выбирают: тогда порядок
    # внутри комнаты задаёт один приоритет категории.
    feed_rank = row.get("feed_rank")
    base = float(feed_rank) if feed_rank is not None else 1.0
    step = settings.ROOM_RANK_PRIORITY_STEP

    fields: dict = {"room_ids": sorted(int(r) for r in priorities)}
    for room_id, sort_order in priorities.items():
        penalty = 1 + int(sort_order or 0) * step
        fields[f"room_rank_{int(room_id)}"] = round(base * penalty, 4)
    return fields


def product_to_doc(row: dict) -> dict:
    """
    Преобразует данные продукта в документ для коллекции products.

    Ожидаемые ключи row:
      id, name, description, sku, price, old_price, is_published, is_verified,
      quantity (опц. — остаток, NULL = товар под заказ), unit (опц. — единица измерения),
      search_attributes (из product_attributes JOIN), search_hints (опц. — выведенные нами
      значения, только в f_*/fn_*, NEC-627), filter_values и filter_layer_on (опц. — слой
      фильтров NEC-634: при включённом f_*/fn_* только из него), created_at, category_id, category_name,
      category_ancestor_ids (опц. — id самой категории и всех предков до корня, любой глубины),
      category_ancestor_names (опц. — имена самой категории и всех предков до корня, для search_text),
      company_id, company_priority_rank (опц.), feed_rank (опц. — порядок в ленте, см. sync.py), image_url,
      room_priorities (опц. — {room_id: приоритет категории в комнате}, см. build_room_fields;
      старый вариант row.room_ids со списком комнат тоже поддерживается)
      source_category_norm (опц. — нормализованная папка поставщика для товара без сопоставленной категории)
    Результирующее поле category_ids[] собирается из category_ancestor_ids (self + все предки).
    """
    created_at = row.get("created_at")
    if isinstance(created_at, datetime):
        created_ts = int(calendar.timegm(created_at.timetuple()))
    else:
        created_ts = 0

    price = float(row["price"]) if row.get("price") is not None else 0.0
    old_price = row.get("old_price")
    category_id = row.get("category_id")

    doc: dict = {
        "id":            str(row["id"]),
        "name":          row.get("name") or "",
        "price":         price,
        "has_discount":  old_price is not None and float(old_price) > price,
        # 0 — «ждёт категории»: поле в схеме обязательное, а id 0 не бывает.
        "category_id":   int(category_id) if category_id is not None else 0,
        "category_name": row.get("category_name") or "",
        "is_public":     product_is_public(row),
        "is_published":  bool(row["is_published"]),
        "is_custom":     bool(row.get("is_custom", False)),
        "is_nationwide": bool(row.get("is_nationwide", False)),
        "created_at":    created_ts,
    }

    # Остаток. В БД numeric и nullable: 0 — нет в наличии, NULL — остатки не
    # ведутся («под заказ»). Поле опциональное, поэтому у товара под заказ его в
    # документе нет — по quantity:>0 такой товар не найдётся, и отличить его от
    # нуля этим фильтром нельзя. Для «можно заказать» рядом лежит in_stock,
    # который есть всегда: отсутствующее поле в Typesense не отфильтровать, а
    # именно это и требуется витрине. Отсутствие ключа в row (вызывающий, который
    # quantity не выбирает) трактуется как «под заказ».
    quantity = row.get("quantity")
    doc["in_stock"] = quantity is None or float(quantity) > 0
    if quantity is not None:
        doc["quantity"] = float(quantity)

    # Единица измерения остатка и цены («шт», «м²», «кг»). В БД NOT NULL с
    # дефолтом «шт», но ключа может не быть в row у вызывающего, который unit не
    # выбирает, — тогда поля нет в документе и витрина показывает число без
    # единицы, а не подставляет чужое «шт».
    if row.get("unit"):
        doc["unit"] = row["unit"]

    if row.get("sku"):
        doc["sku"] = row["sku"]
    if row.get("brand"):
        doc["brand"] = row["brand"]
    if row.get("description"):
        doc["description"] = row["description"]
    if old_price is not None:
        doc["old_price"] = float(old_price)
    ancestor_ids = row.get("category_ancestor_ids")
    if category_id is None:
        category_ids: list[int] = []
    elif ancestor_ids:
        category_ids = sorted({int(a) for a in ancestor_ids if a is not None})
    else:
        category_ids = [int(category_id)]
    doc["category_ids"] = category_ids
    # Папка поставщика: по ней кабинет показывает товары одной строки очереди.
    if row.get("source_category_norm"):
        doc["source_category_norm"] = row["source_category_norm"]
    if row.get("company_id"):
        doc["company_id"] = int(row["company_id"])
    if row.get("company_name"):
        doc["company_name"] = row["company_name"]
    company_priority_rank = row.get("company_priority_rank")
    if company_priority_rank is not None:
        doc["company_priority_rank"] = int(company_priority_rank)
    feed_rank = row.get("feed_rank")
    if feed_rank is not None:
        doc["feed_rank"] = float(feed_rank)
    # После feed_rank: room_rank_* считается от него.
    doc.update(build_room_fields(row))
    if row.get("image_url"):
        doc["image_thumbnail"] = row["image_url"]
    # Все картинки товара рядом с главной: image_urls / image_thumbnails.
    doc.update(build_image_fields(row))
    # Готовая share-ссылка карточки. Считается из id, в БД не хранится —
    # тот же кодек, что отдаёт ProductResponse.share_url, поэтому ссылка из
    # выдачи и ссылка из детальной ручки совпадают. share_code в документ не
    # кладём: детальная ручка товара принимает код и резолвит его сама.
    share_url = build_share_url("product", int(row["id"]))
    if share_url:
        doc["share_url"] = share_url
    city_ids = row.get("city_ids")
    if city_ids is not None:
        doc["city_ids"] = [int(c) for c in city_ids]

    search_text = build_product_search_text(row)
    if search_text:
        doc["search_text"] = search_text

    # Динамические атрибуты: attr_tsvet, attr_stil, ... и поля фильтров f_*/fn_*
    doc.update(build_attr_fields(row.get("search_attributes")))
    if row.get("filter_layer_on"):
        # Слой фильтров (NEC-634): фильтры — только разобранное по словарям.
        doc.update(build_filter_fields(row.get("filter_values")))
        return doc
    filters = build_filter_fields(row.get("search_attributes"))
    # Выведенные нами значения (NEC-627) — только в фильтры, никогда в attr_*:
    # выпущенные сборки показывают каждый attr_* на карточке, а там должно быть
    # только то, что указал производитель. Запрос уже отбросил характеристики,
    # которые у товара есть от производителя.
    for field, values in build_filter_fields(row.get("search_hints")).items():
        target = filters.setdefault(field, [])
        target.extend(v for v in values if v not in target)
    if overrides := row.get("filter_layer_overrides"):
        normalized = row.get("filter_values") or {}
        for name in overrides:
            filters.pop(filter_field(name), None)
            filters.pop(filter_field(name, numeric=True), None)
            if name in normalized:
                filters.update(build_filter_fields({name: normalized[name]}))
    doc.update(filters)

    return doc


def specialist_to_doc(row: dict, specializations: list[str], segments: list[str] | None = None) -> dict:
    """Преобразует данные специалиста в документ для коллекции specialists."""
    doc: dict = {
        "id":               str(row["id"]),
        "full_name":        row.get("full_name") or "",
        "role":             row.get("role") or "",
        "experience_years": int(row.get("experience_years") or 0),
        "projects_count":   int(row.get("projects_count") or 0),
        "specializations":  specializations or [],
        "segments":         segments or [],
        "is_public":        specialist_is_public(row),
        # Отдельно от is_public для очереди модерации в админке: «не проверен»
        # и «сам скрыл профиль» там — разные вопросы.
        "is_verified":      bool(row.get("is_verified", False)),
        "is_nationwide":    bool(row.get("is_nationwide", False)),
    }
    if row.get("about"):
        doc["about"] = row["about"]
    if row.get("company_name"):
        doc["company_name"] = row["company_name"]
    if row.get("avatar_thumbnail"):
        doc["avatar_thumbnail"] = row["avatar_thumbnail"]
    city_ids = row.get("city_ids")
    if city_ids is not None:
        doc["city_ids"] = [int(c) for c in city_ids]
    priority_rank = row.get("priority_rank")
    if priority_rank is not None:
        doc["priority_rank"] = int(priority_rank)
    doc.update(_availability_fields(row))
    # Работы мастера: текст для поиска по задаче и id канона для фасета.
    if row.get("works_text"):
        doc["works_text"] = row["works_text"]
    if row.get("work_ids"):
        doc["work_ids"] = [int(work_id) for work_id in row["work_ids"]]
    # Сколько работ с ценой. Отдельным числом, а не флагом: порог «прайс
    # заполнен» выбирает сортировка, и менять его без реиндекса нельзя было бы.
    doc["priced_works_count"] = int(row.get("priced_works_count") or 0)
    return doc


def _availability_fields(row: dict) -> dict:
    """Занятость мастера для сортировки и бейджа на карточке в списке.

    `availability_rank` есть у каждого документа, иначе сортировать по нему
    нельзя. У эксперта он всегда 0: списки экспертов и мастеров раздельные
    (`role`), и константа их порядок не меняет.

    Ранг зависит от времени — «свободен» протухает, `busy_until` проходит — и
    меняется без записи в базу. Обновляет его `specialist_reconciliation_loop`,
    который раз в час пересинхронизирует всех живых специалистов.
    """
    if row.get("role") != "master":
        return {"availability_rank": 0}
    availability = effective_availability(
        row.get("availability_status"),
        row.get("busy_until"),
        row.get("availability_confirmed_at"),
    )
    fields: dict = {
        "availability_rank": availability.rank,
        "availability_state": availability.state,
    }
    if availability.busy_until is not None:
        # Полночь по Москве: клиент рисует из числа дату «освободится 12 октября».
        moment = datetime.combine(availability.busy_until, time.min, tzinfo=MOSCOW)
        fields["busy_until"] = int(moment.timestamp())
    return fields


def category_to_doc(row: dict) -> dict:
    """Преобразует категорию в документ коллекции catalog."""
    parent_id = row.get("parent_id")
    doc: dict = {
        "id":         f"cat_{row['id']}",
        "name":       row.get("name") or "",
        "type":       "category",
        "sort_order": int(row.get("sort_order") or 0),
        "is_root":    parent_id is None,
        "is_public":  catalog_is_public(row),
    }
    if parent_id:
        doc["parent_id"] = f"cat_{parent_id}"
    if row.get("thumbnail_url"):
        doc["thumbnail_url"] = row["thumbnail_url"]
    if row.get("suggested_by_company_id"):
        doc["suggested_by_company_id"] = int(row["suggested_by_company_id"])
    return doc


def project_to_doc(row: dict) -> dict:
    """
    Преобразует проект в документ коллекции projects.

    Ожидаемые ключи row:
      id, name, description, type, is_active, is_published, specialist_id, specialist_name,
      company_id (опционально — компания специалиста, NULL для независимых),
      product_count, attributes (JSONB: {"Стиль": "...", "Бюджет проекта": "..."})
    """
    created_at = row.get("created_at")
    if isinstance(created_at, datetime):
        created_ts = int(calendar.timegm(created_at.timetuple()))
    else:
        created_ts = int(created_at) if created_at else 0

    doc: dict = {
        "id":           str(row["id"]),
        "name":         row.get("name") or "",
        "type":         row.get("type") or "",
        "is_public":    project_is_public(row),
        "is_published": bool(row.get("is_published", False)),
        "is_idea":      bool(row.get("is_idea", False)),
        "created_by_admin": bool(row.get("created_by_admin", False)),
        "created_at":   created_ts,
    }
    if row.get("description"):
        doc["description"] = row["description"]
    if row.get("specialist_id"):
        doc["specialist_id"] = int(row["specialist_id"])
    if row.get("specialist_name"):
        doc["specialist_name"] = row["specialist_name"]
    # Работы мастера живут в его портфолио, а не в общих лентах: по этому полю
    # их отделяют от работ экспертов. У админского проекта автора нет, поле пустое.
    doc["specialist_role"] = row.get("specialist_role") or ""
    if row.get("company_id") is not None:
        doc["company_id"] = int(row["company_id"])
    product_count = row.get("product_count")
    if product_count is not None:
        doc["product_count"] = int(product_count)
    if row.get("thumbnail_url"):
        doc["thumbnail_url"] = row["thumbnail_url"]
    # Вся галерея проекта рядом с обложкой: image_urls / image_thumbnails.
    doc.update(build_image_fields(row))
    # Порядок в чередующейся ленте (реальный / наш): формула — в sync.py.
    # Поле optional, поэтому вызывающие, которые его не выбирают, не падают —
    # но и сортировка feed_slot:asc для таких документов бессмысленна.
    feed_slot = row.get("feed_slot")
    if feed_slot is not None:
        doc["feed_slot"] = int(feed_slot)

    # Динамические атрибуты: attr_stil, attr_byudzhet_proekta, ...
    doc.update(build_attr_fields(row.get("attributes")))
    return doc


def article_to_doc(row: dict) -> dict:
    """
    Преобразует статью в документ коллекции articles.

    Ожидаемые ключи row:
      id, title, excerpt, cover_url, specialist_id,
      specialist_name, company_id, is_published, published_at, views_count,
      reading_minutes, created_at, specialist_is_verified, specialist_is_published
    """
    def _ts(value) -> int:
        if isinstance(value, datetime):
            return int(calendar.timegm(value.timetuple()))
        return int(value) if value else 0

    doc: dict = {
        "id":              str(row["id"]),
        "title":           row.get("title") or "",
        "is_public":       article_is_public(row),
        "is_published":    bool(row.get("is_published", False)),
        "created_by_admin": bool(row.get("created_by_admin", False)),
        "views_count":     int(row.get("views_count") or 0),
        "reading_minutes": int(row.get("reading_minutes") or 0),
        "created_at":      _ts(row.get("created_at")),
    }
    if row.get("excerpt"):
        doc["excerpt"] = row["excerpt"]
    if row.get("specialist_id"):
        doc["specialist_id"] = int(row["specialist_id"])
    display_author = row.get("specialist_name") or row.get("author_name")
    if display_author:
        doc["specialist_name"] = display_author
    if row.get("company_id") is not None:
        doc["company_id"] = int(row["company_id"])
    if row.get("cover_url"):
        doc["cover_url"] = row["cover_url"]
    if row.get("published_at"):
        doc["published_at"] = _ts(row["published_at"])
    return doc


def room_to_doc(row: dict) -> dict:
    """Преобразует комнату в документ коллекции catalog."""
    doc: dict = {
        "id":        f"room_{row['id']}",
        "name":      row.get("name") or "",
        "type":      "room",
        "sort_order": int(row.get("sort_order") or 0),
        "is_public": catalog_is_public(row),
    }
    if row.get("thumbnail_url"):
        doc["thumbnail_url"] = row["thumbnail_url"]
    return doc


def company_to_doc(row: dict) -> dict:
    """
    Преобразует данные компании в документ для коллекции companies.

    Ожидаемые ключи row:
      id, name, description, logo_thumbnail, is_published, is_verified,
      is_nationwide, city_ids (list[int]), created_at, services_text (опц.)
    """
    created_at = row.get("created_at")
    if isinstance(created_at, datetime):
        created_ts = int(calendar.timegm(created_at.timetuple()))
    else:
        created_ts = int(created_at) if created_at else 0

    doc: dict = {
        "id":            str(row["id"]),
        "name":          row.get("name") or "",
        "is_public":     company_is_public(row),
        "is_verified":   bool(row.get("is_verified", False)),
        "is_nationwide": bool(row.get("is_nationwide", False)),
        "created_at":    created_ts,
    }
    if row.get("description"):
        doc["description"] = row["description"]
    if row.get("services_text"):
        doc["services_text"] = row["services_text"]
    if row.get("logo_thumbnail"):
        doc["logo_thumbnail"] = row["logo_thumbnail"]
    city_ids = row.get("city_ids")
    if city_ids is not None:
        doc["city_ids"] = [int(c) for c in city_ids]
    priority_rank = row.get("priority_rank")
    if priority_rank is not None:
        doc["priority_rank"] = int(priority_rank)
    return doc


