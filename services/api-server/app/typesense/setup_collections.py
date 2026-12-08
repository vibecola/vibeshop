"""
Инициализация коллекций Typesense.
Запуск: uv run python -m app.typesense.setup_collections
"""
import os
import tempfile

from typesense.exceptions import ObjectAlreadyExists

from app.typesense.client import get_typesense_admin_client, get_typesense_client
from app.typesense.search_config import SEARCH_STOPWORDS, apply_search_sets
from app.utils.logging import get_logger

logger = get_logger("typesense.setup")

# Правила аналитики (Typesense v30+). Генерируются для каждой коллекции отдельно
# Flush каждые TYPESENSE_ANALYTICS_FLUSH_INTERVAL секунд (60с в docker-compose)
ANALYTICS_COLLECTIONS = ["products", "specialists", "catalog", "projects"]

# Нативные правила популярных запросов с expand_query:
# Typesense сам агрегирует поисковые запросы и достраивает частичные слова до полных токенов
ANALYTICS_RULES = [
    {
        "name": "search_suggestions_products",
        "type": "popular_queries",
        "event_type": "search",
        "collection": "products",
        "params": {
            "destination_collection": "search_suggestions",
            "expand_query": True,
            "limit": 1000,
        },
    },
]

# Своя коллекция на каждую вкладку: общая no_hits_queries смешивала их, и
# «диван» числился ненайденным, потому что его не нашли среди специалистов.
# no_hits_queries оставлена как история до 2026-09-29.
def no_hits_collection(coll: str) -> str:
    return f"no_hits_{coll}"


for coll in ANALYTICS_COLLECTIONS:
    ANALYTICS_RULES.append({
        "name": f"no_hits_queries_{coll}",
        "type": "nohits_queries",
        "collection": coll,
        "event_type": "search",
        "params": {
            "destination_collection": no_hits_collection(coll),
            "limit": 1000,
            "capture_search_requests": True, # Typesense сам ловит нулевые результаты
        }
    })

# Правила popular_queries, которые нужно удалить если они ещё существуют в Typesense
_REMOVED_RULES = [f"popular_queries_{coll}" for coll in ANALYTICS_COLLECTIONS]

# Стоп-слова русского поиска — служебные слова запроса, не несущие смысла для
# полнотекстового поиска («ищу диван» ищем как «диван»).
STOPWORD_SETS: list[dict] = [
    {
        "name": "ru_search_stopwords",
        "stopwords": SEARCH_STOPWORDS,
        "locale": "ru",
    },
]

COLLECTIONS: list[dict] = [
    {
        "name": "products",
        "fields": [
            {"name": "name",                 "type": "string",  "locale": "ru", "stem": True},
            {"name": "description",          "type": "string",  "optional": True, "locale": "ru", "stem": True},
            {"name": "sku",                  "type": "string",   "optional": True},
            # Категория + бренд + значения характеристик одной строкой — чтобы товары
            # с «техническими» названиями находились по запросам вида «плитка серая 60х60».
            {"name": "search_text",          "type": "string",   "optional": True, "locale": "ru", "stem": True},
            # locale=ru обязателен и у фасетных строк, по которым ищут: без него
            # кириллица сравнивается с учётом регистра — «Древосил» находит
            # 2206 товаров, «древосил» ни одного.
            {"name": "brand",                "type": "string",   "optional": True, "facet": True, "locale": "ru"},
            {"name": "price",                "type": "float",    "facet": True},
            {"name": "old_price",            "type": "float",    "optional": True},
            {"name": "has_discount",         "type": "bool",     "facet": True},
            # Скидка компании (NEC-612) — отдельный признак, не has_discount:
            # товар под ней не акционный и в «Акции» не попадает. price при
            # этом уже снижена; здесь — процент, цена до скидки и срок, чтобы
            # клиент нарисовал плашку. Нет скидки — нет ни одного из трёх ключей.
            {"name": "company_discount_percent",      "type": "int32", "optional": True, "facet": True},
            {"name": "price_before_company_discount", "type": "float", "optional": True, "index": False},
            {"name": "company_discount_ends_at",      "type": "int64", "optional": True, "index": False},
            # Остаток товара. optional: NULL в БД («под заказ») в документ не
            # попадает, поэтому фильтр наличия строится по in_stock, а quantity
            # нужен для показа «осталось N» и порогов вида quantity:<5.
            {"name": "quantity",             "type": "float",    "optional": True, "facet": True},
            {"name": "in_stock",             "type": "bool",     "facet": True, "optional": True},
            # Единица измерения остатка и цены («шт», «м²», «кг»). В БД NOT NULL
            # с дефолтом «шт», но поле optional: в уже сохранённых до реиндекса
            # документах его нет, а витрине нужно уметь показать карточку и без него.
            {"name": "unit",                 "type": "string",   "optional": True, "facet": True},
            {"name": "category_id",          "type": "int32",    "facet": True},
            {"name": "category_name",        "type": "string",   "facet": True, "locale": "ru", "stem": True},
            {"name": "category_ids",         "type": "int32[]",  "facet": True},
            # Папка поставщика (ключ очереди категорий). Только для фильтра:
            # «товары этой папки» в кабинете и в шторке выбора полки.
            {"name": "source_category_norm", "type": "string",   "optional": True},
            {"name": "room_ids",             "type": "int32[]",  "facet": True, "optional": True},
            {"name": "company_id",           "type": "int32",    "facet": True, "optional": True},
            {"name": "company_name",         "type": "string",   "facet": True, "optional": True, "locale": "ru"},
            {"name": "company_priority_rank", "type": "int32",   "optional": True, "sort": True},
            # Порядок в листинге и ленте «Рекомендуем»: чередует компании, отдавая
            # приоритетным больше показов. Формула — в app/typesense/sync.py.
            {"name": "feed_rank",             "type": "float",   "optional": True, "sort": True},
            # Порядок внутри конкретной комнаты: одно поле на комнату товара
            # (room_rank_1, room_rank_4, ...). Приоритет категории зависит от
            # выбранной комнаты, а feed_rank один на товар — отсюда набор полей.
            # Формула — в app/typesense/indexer.py::build_room_fields.
            {"name": "room_rank_.*",          "type": "float",   "optional": True},
            {"name": "image_thumbnail",       "type": "string",   "optional": True, "index": False},
            # Все изображения товара в порядке карточки; главная — нулевой
            # элемент и она же лежит в image_thumbnail. index: False — поля
            # только на отдачу, галерея карточки собирается из выдачи, без
            # отдельного запроса к API. optional: у товара без картинок в
            # документе их нет вовсе (см. build_image_fields в indexer.py).
            {"name": "image_urls",            "type": "string[]", "optional": True, "index": False},
            {"name": "image_thumbnails",      "type": "string[]", "optional": True, "index": False},
            # Готовая share-ссылка erablaga.ru/p/{code}. Считается из id
            # (app/utils/short_code.py), в БД не хранится. index: False —
            # поле только на отдачу: искать и фильтровать по нему незачем,
            # а share_code в документе не нужен вовсе, потому что детальная
            # ручка товара резолвит код сама (resolve_id), в отличие от видео.
            {"name": "share_url",            "type": "string",   "optional": True, "index": False},
            {"name": "is_public",            "type": "bool",     "facet": True},
            {"name": "is_published",         "type": "bool",     "facet": True},
            {"name": "is_custom",            "type": "bool",     "facet": True},
            {"name": "is_nationwide",        "type": "bool",     "facet": True, "optional": True},
            {"name": "city_ids",             "type": "int32[]",  "facet": True, "optional": True},
            {"name": "created_at",           "type": "int64",    "sort": True},
            {"name": "attr_.*",              "type": "auto",     "facet": True},
            # Поля фильтров по характеристикам (NEC-452): f_* — все значения
            # строками, fn_* — числа для «от–до». attr_* выше держат первое
            # значение строкой ради выпущенных сборок и остаются как были.
            {"name": "f_.*",                 "type": "string[]", "facet": True, "optional": True},
            {"name": "fn_.*",                "type": "float[]",  "facet": True, "optional": True},
        ],
        "default_sorting_field": "created_at",
    },
    {
        "name": "specialists",
        "fields": [
            {"name": "full_name",        "type": "string",  "locale": "ru", "stem": True},
            {"name": "about",            "type": "string",  "optional": True, "locale": "ru", "stem": True},
            {"name": "role",             "type": "string",    "facet": True},
            {"name": "experience_years", "type": "int32",     "facet": True},
            {"name": "projects_count",   "type": "int32",     "facet": True, "sort": True, "optional": True},
            {"name": "specializations",  "type": "string[]",  "facet": True},
            {"name": "segments",         "type": "string[]",  "facet": True, "optional": True},
            {"name": "priority_rank",    "type": "int32",     "optional": True, "sort": True},
            # Занятость мастера (app/utils/availability.py). Ранг — для сортировки
            # перед priority_rank и для filter_by `availability_rank:<4` в списке
            # по специальности; у эксперта всегда 0.
            {"name": "availability_rank",  "type": "int32",  "facet": True, "optional": True, "sort": True},
            {"name": "availability_state", "type": "string", "facet": True, "optional": True},
            {"name": "busy_until",         "type": "int64",  "optional": True, "index": False},
            # Работы мастера (migrations/194): по works_text его находят по задаче,
            # work_ids — фасет канона, priced_works_count — сколько работ с ценой.
            {"name": "works_text",         "type": "string",  "optional": True, "locale": "ru", "stem": True},
            {"name": "work_ids",           "type": "int32[]", "facet": True, "optional": True},
            {"name": "priced_works_count", "type": "int32",   "optional": True, "sort": True},
            {"name": "company_name",     "type": "string",    "facet": True, "optional": True, "locale": "ru"},
            {"name": "avatar_thumbnail", "type": "string",    "optional": True, "index": False},
            {"name": "is_public",        "type": "bool",      "facet": True},
            {"name": "is_verified",      "type": "bool",      "facet": True, "optional": True},
            {"name": "is_nationwide",    "type": "bool",      "facet": True},
            {"name": "city_ids",         "type": "int32[]",   "facet": True, "optional": True},
        ],
    },
    {
        "name": "catalog",
        "fields": [
            {"name": "name",       "type": "string",  "locale": "ru", "stem": True},
            {"name": "type",       "type": "string",  "facet": True},
            {"name": "parent_id",  "type": "string",  "facet": True, "optional": True},
            {"name": "thumbnail_url", "type": "string",  "optional": True, "index": False},
            {"name": "sort_order", "type": "int32",   "sort": True},
            {"name": "is_root",    "type": "bool",    "facet": True, "optional": True},
            {"name": "is_public",  "type": "bool",    "facet": True},
            {"name": "suggested_by_company_id", "type": "int32", "facet": True, "optional": True},
        ],
        "default_sorting_field": "sort_order",
    },
    {
        "name": "projects",
        "fields": [
            {"name": "name",            "type": "string",  "locale": "ru", "stem": True},
            {"name": "description",     "type": "string",  "optional": True, "locale": "ru", "stem": True},
            {"name": "type",            "type": "string",  "facet": True},
            {"name": "specialist_name", "type": "string",  "facet": True, "optional": True, "locale": "ru"},
            {"name": "specialist_id",   "type": "int32",   "facet": True, "optional": True},
            {"name": "specialist_role", "type": "string",  "facet": True, "optional": True},
            {"name": "company_id",      "type": "int32",   "facet": True, "optional": True},
            {"name": "product_count",   "type": "int32",   "optional": True},
            {"name": "thumbnail_url",   "type": "string",  "optional": True, "index": False},
            # Вся галерея проекта; обложка — нулевой элемент и она же в
            # thumbnail_url. Смысл полей тот же, что у товара.
            {"name": "image_urls",        "type": "string[]", "optional": True, "index": False},
            {"name": "image_thumbnails",  "type": "string[]", "optional": True, "index": False},
            {"name": "is_public",       "type": "bool",    "facet": True},
            {"name": "is_published",    "type": "bool",    "facet": True},
            {"name": "is_idea",         "type": "bool",    "facet": True},
            {"name": "created_by_admin", "type": "bool", "facet": True, "optional": True},
            # Порядок в ленте, чередующей реальные интерьеры с созданными в
            # админке (сортировка feed_slot:asc). Формула — в sync.py.
            {"name": "feed_slot",       "type": "int32",   "optional": True, "sort": True},
            {"name": "created_at",      "type": "int64",   "sort": True},
            {"name": "attr_.*",         "type": "auto",    "facet": True},
        ],
        "default_sorting_field": "created_at",
    },
    {
        "name": "video_posts",
        "fields": [
            {"name": "title",       "type": "string", "optional": True, "locale": "ru", "stem": True},
            {"name": "description", "type": "string", "optional": True, "locale": "ru", "stem": True},
            {"name": "author_type", "type": "string", "facet": True},
            {"name": "author_id",   "type": "int32",  "facet": True},
            # Имя и аватар автора денормализованы в документ: детальной ручки у
            # видео нет, карточку целиком рисует индекс, и отдельный запрос за
            # автором добавил бы роунд-трип перед отрисовкой ленты. Цена —
            # ресинк при переименовании (sync.resync_author_video_posts).
            # author_name индексируемый: по нему ищут «видео такой-то компании».
            {"name": "author_name", "type": "string", "facet": True, "optional": True, "locale": "ru"},
            {"name": "author_avatar_url", "type": "string", "optional": True, "index": False},
            {"name": "duration_seconds", "type": "int32", "optional": True},
            {"name": "poster_url",  "type": "string", "optional": True, "index": False},
            # Пропорции готового ролика. Нужны ДО загрузки плеера — чтобы плитка
            # в ленте не прыгала, когда подгрузится постер. Из HLS они тоже
            # достаются (RESOLUTION в #EXT-X-STREAM-INF), но уже после манифеста,
            # то есть поздно. optional: у роликов до миграции 152 их нет.
            {"name": "width",       "type": "int32",  "optional": True},
            {"name": "height",      "type": "int32",  "optional": True},
            # share_code индексируемый — по нему резолвится диплинк
            # (filter_by=share_code:=<code>), детальной ручки для этого нет.
            # share_url — готовая ссылка, только на отдачу.
            {"name": "share_code",  "type": "string", "facet": True, "optional": True},
            {"name": "share_url",   "type": "string", "optional": True, "index": False},
            # hls_master_url в документе нет намеренно. Адрес плейлиста выдаёт
            # только GET /video-posts/{id}/playlist — это единственная точка,
            # через которую проходит запуск плеера, и потому единственное место,
            # где однажды появится преролл или подписанные сегменты. Клиент,
            # выучивший адрес из индекса, в тот день перестал бы играть видео,
            # а старые сборки чинятся только принудительным обновлением.
            {"name": "is_public",   "type": "bool",   "facet": True},
            # Поля кабинета автора. Списочной ручки в API нет — свои видео автор
            # видит только здесь, поэтому в индексе должно лежать всё, что рисует
            # карточку: стадия транскода, флаги публикации, прогресс и причина
            # ошибки. Без них лента автора показывала бы «в очереди» вечно.
            {"name": "status",      "type": "string", "facet": True},
            {"name": "is_verified", "type": "bool",   "facet": True},
            {"name": "is_active",   "type": "bool",   "facet": True},
            {"name": "progress_percent", "type": "int32", "optional": True},
            {"name": "error_message", "type": "string", "optional": True, "index": False},
            {"name": "created_at",  "type": "int64",  "sort": True},
        ],
        "default_sorting_field": "created_at",
    },
    {
        "name": "articles",
        "fields": [
            {"name": "title",            "type": "string",  "locale": "ru", "stem": True},
            {"name": "excerpt",          "type": "string",  "optional": True, "locale": "ru", "stem": True},
            {"name": "specialist_name",  "type": "string",  "facet": True, "optional": True, "locale": "ru"},
            {"name": "created_by_admin", "type": "bool",    "facet": True, "optional": True},
            {"name": "specialist_id",    "type": "int32",   "facet": True, "optional": True},
            {"name": "company_id",       "type": "int32",   "facet": True, "optional": True},
            {"name": "cover_url",        "type": "string",  "optional": True, "index": False},
            # facet=true — Typesense возвращает по числовому фасету stats.sum,
            # из него берётся карточка «Просмотры» в кабинете (без агрегатов в API).
            {"name": "views_count",      "type": "int32",   "facet": True, "optional": True, "sort": True},
            {"name": "reading_minutes",  "type": "int32",   "optional": True},
            {"name": "is_public",        "type": "bool",    "facet": True},
            {"name": "is_published",     "type": "bool",    "facet": True},
            {"name": "published_at",     "type": "int64",   "optional": True, "sort": True},
            {"name": "created_at",       "type": "int64",   "sort": True},
        ],
        "default_sorting_field": "created_at",
    },
    {
        "name": "companies",
        "fields": [
            {"name": "name",            "type": "string",   "locale": "ru", "stem": True},
            {"name": "description",     "type": "string",   "optional": True, "locale": "ru", "stem": True},
            # Названия и описания услуг через перевод строки: по «выезд
            # дизайнера» компания должна находиться так же, как по названию.
            # Пресет mobile_search_companies получает поле в query_by.
            {"name": "services_text",   "type": "string",   "optional": True, "locale": "ru", "stem": True},
            {"name": "logo_thumbnail",  "type": "string",   "optional": True, "index": False},
            {"name": "is_public",       "type": "bool",     "facet": True},
            {"name": "is_verified",     "type": "bool",     "facet": True},
            {"name": "is_nationwide",   "type": "bool",     "facet": True},
            {"name": "city_ids",        "type": "int32[]",  "facet": True, "optional": True},
            {"name": "priority_rank",   "type": "int32",    "optional": True, "sort": True},
            {"name": "created_at",      "type": "int64",    "sort": True},
        ],
        "default_sorting_field": "created_at",
    },
    {
        "name": "popular_queries",
        "fields": [
            {"name": "q",         "type": "string", "locale": "ru"},
            {"name": "count",     "type": "int32", "sort": True},
            {"name": "is_public", "type": "bool"},
        ],
        "default_sorting_field": "count",
    },
    {
        "name": "search_suggestions",
        "fields": [
            {"name": "q",     "type": "string", "locale": "ru"},
            {"name": "count", "type": "int32",  "sort": True},
        ],
        "default_sorting_field": "count",
    },
    {
        "name": "no_hits_queries",
        "fields": [
            {"name": "q",     "type": "string", "locale": "ru"},
            {"name": "count", "type": "int32", "sort": True},
        ],
        "default_sorting_field": "count",
    },
    *[
        {
            "name": no_hits_collection(coll),
            "fields": [
                {"name": "q",     "type": "string", "locale": "ru"},
                {"name": "count", "type": "int32", "sort": True},
            ],
            "default_sorting_field": "count",
        }
        for coll in ANALYTICS_COLLECTIONS
    ],
]


# Каталог берём у ОС, а не хардкодим "/tmp": в контейнере gettempdir() и так даёт
# "/tmp" (TMPDIR нигде не задан), а на Windows такого пути нет — нативный запуск
# из-под VS Code падал на записи и терял ключ между перезапусками.
_SEARCH_KEY_CACHE_FILE = os.path.join(tempfile.gettempdir(), "ts_search_key")
_SEARCH_KEY_DESCRIPTION = "buildshop-search-key"


def _load_cached_key() -> str | None:
    """Читает автоматически сгенерированный ключ из файла."""
    try:
        with open(_SEARCH_KEY_CACHE_FILE) as f:
            return f.read().strip() or None
    except FileNotFoundError:
        return None


def _save_cached_key(value: str) -> None:
    """Сохраняет ключ в файл для переиспользования после вайпа Typesense."""
    try:
        with open(_SEARCH_KEY_CACHE_FILE, "w") as f:
            f.write(value)
    except Exception as e:
        logger.warning(f"Не удалось сохранить search key в файл: {e}")


def setup_search_key() -> None:
    """
    Регистрирует search-only ключ в Typesense.

    - Если TYPESENSE_SEARCH_KEY задан в конфиге — использует его.
    - Если не задан — пробует загрузить из кеш-файла (остался от предыдущего запуска).
    - Если файла нет — автоматически генерирует новый ключ.

    Регистрирует ключ в Typesense (идемпотентно). Мутирует settings.TYPESENSE_SEARCH_KEY,
    чтобы SearchKeyService видел актуальное значение без перезапуска.
    """
    import secrets as _secrets

    from app.config import settings

    client = get_typesense_client()

    search_key_value = settings.TYPESENSE_SEARCH_KEY

    if not search_key_value:
        search_key_value = _load_cached_key()
        if search_key_value:
            logger.info("TYPESENSE_SEARCH_KEY загружен из кеш-файла")
        else:
            search_key_value = _secrets.token_urlsafe(32)
            logger.info("TYPESENSE_SEARCH_KEY не задан — сгенерирован автоматически")

    # Проверяем, зарегистрирован ли ключ в Typesense (по первым 4 символам)
    try:
        existing = client.keys.retrieve()
        for key in existing.get("keys", []):
            prefix = key.get("value_prefix", "")
            if prefix and search_key_value.startswith(prefix):
                logger.info("Search key уже существует в Typesense")
                _save_cached_key(search_key_value)
                settings.TYPESENSE_SEARCH_KEY = search_key_value
                return
    except Exception as e:
        logger.warning(f"Не удалось получить список ключей Typesense: {e}")

    # Создаём ключ
    try:
        client.keys.create({
            "actions": ["documents:search"],
            "collections": ["*"],
            "description": _SEARCH_KEY_DESCRIPTION,
            "value": search_key_value,
        })
        logger.info("Search key создан в Typesense")
    except Exception as e:
        logger.error(f"Ошибка создания search key: {e}")
        raise

    _save_cached_key(search_key_value)
    settings.TYPESENSE_SEARCH_KEY = search_key_value


def setup_collections() -> None:
    client = get_typesense_admin_client()
    for schema in COLLECTIONS:
        try:
            client.collections.create(schema)
            logger.info(f"Коллекция '{schema['name']}' создана")
        except ObjectAlreadyExists:
            logger.info(f"Коллекция '{schema['name']}' уже существует, пропускаем")

    setup_search_key()

    # Создаём/обновляем стоп-слова русского поиска
    for sw in STOPWORD_SETS:
        try:
            payload = dict(sw)
            name = payload.pop("name")
            client.stopwords.upsert(name, payload)
            logger.info(f"Stopword set '{name}' создан/обновлён")
        except Exception as e:
            logger.warning(f"Не удалось создать stopword set '{sw['name']}': {e}")

    # Удаляем устаревшие правила popular_queries (если остались от предыдущих запусков)
    for rule_name in _REMOVED_RULES:
        try:
            client.analytics.rules[rule_name].delete()
            logger.info(f"Устаревшее правило '{rule_name}' удалено")
        except Exception:
            pass  # Правила нет — ок

    # Создаём правила аналитики
    for rule in ANALYTICS_RULES:
        try:
            r_payload = dict(rule)
            r_name = r_payload.pop("name")
            client.analytics.rules.upsert(r_name, r_payload)
            logger.info(f"Правило аналитики '{r_name}' создано/обновлено")
        except Exception as e:
            logger.warning(f"Не удалось создать правило '{rule['name']}': {e}")

    try:
        apply_search_sets(client)
        logger.info("Наборы курации и синонимов записаны и привязаны")
    except Exception as e:
        logger.warning(f"Не удалось записать наборы курации и синонимов: {e}")

    # Уже существующие коллекции create() пропускает как есть (ObjectAlreadyExists) —
    # подтягиваем в них поля, добавленные в COLLECTIONS с момента их создания.
    update_collection_fields()


def update_collection_fields() -> None:
    """
    Применяет миграции схемы к существующим коллекциям.

    Хранятся только актуальные миграции — выполненные удаляются при
    следующей чистке. Новые окружения получают актуальную схему через
    setup_collections() (COLLECTIONS), эта функция нужна только для
    in-place изменений уже созданных коллекций.
    """
    client = get_typesense_admin_client()

    # specialists.is_verified — очередь «На верификацию» в админке. is_public
    # склеивает проверку с активностью и публикацией, и скрытый профиль
    # проверенного специалиста читался бы как непроверенный. После добавления
    # нужен `reindex --specialists`: до него поля нет ни в одном документе.
    try:
        schema = client.collections["specialists"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "is_verified" not in existing:
            client.collections["specialists"].update({
                "fields": [
                    {"name": "is_verified", "type": "bool", "facet": True, "optional": True},
                ]
            })
            logger.info(
                "specialists.is_verified: поле добавлено — требуется "
                "`python -m app.typesense.reindex --specialists`"
            )
        else:
            logger.info("specialists.is_verified: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить specialists.is_verified: {e}")

    # projects.specialist_role — роль автора: работы мастеров не идут в общие
    # ленты. Значения берутся из БД: после добавления нужен `reindex --projects`.
    try:
        schema = client.collections["projects"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "specialist_role" not in existing:
            client.collections["projects"].update({
                "fields": [
                    {"name": "specialist_role", "type": "string", "facet": True, "optional": True},
                ]
            })
            logger.info(
                "projects.specialist_role: поле добавлено — требуется "
                "`python -m app.typesense.reindex --projects`"
            )
        else:
            logger.info("projects.specialist_role: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить projects.specialist_role: {e}")

    # products.room_ids — комнаты, к которым привязан товар (через категории).
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "room_ids" not in existing:
            client.collections["products"].update({
                "fields": [
                    {"name": "room_ids", "type": "int32[]", "facet": True, "optional": True},
                ]
            })
            logger.info("products.room_ids: поле добавлено")
        else:
            logger.info("products.room_ids: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить products.room_ids: {e}")

    # products.f_.* / fn_.* — поля фильтров по характеристикам (NEC-452). Значения
    # берутся только из БД: после добавления нужен `reindex --products`, до него
    # фильтр по ним не находит ничего.
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        missing = [
            f for f in (
                {"name": "f_.*", "type": "string[]", "facet": True, "optional": True},
                {"name": "fn_.*", "type": "float[]", "facet": True, "optional": True},
            )
            if f["name"] not in existing
        ]
        if missing:
            client.collections["products"].update({"fields": missing})
            logger.info(
                f"products: поля фильтров {[f['name'] for f in missing]} добавлены — требуется "
                "`python -m app.typesense.reindex --products`"
            )
        else:
            logger.info("products.f_.*/fn_.*: поля уже существуют, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить поля фильтров products.f_.*/fn_.*: {e}")

    # products.room_rank_.* — порядок товара внутри каждой его комнаты (NEC-486).
    # Как и feed_rank, значения не выводятся из уже сохранённых документов: после
    # добавления поля обязателен полный реиндекс товаров, иначе сортировка
    # room_rank_<id>:asc даст произвольный порядок.
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "room_rank_.*" not in existing:
            client.collections["products"].update({
                "fields": [
                    {"name": "room_rank_.*", "type": "float", "optional": True},
                ]
            })
            logger.info(
                "products.room_rank_.*: поле добавлено — требуется "
                "`python -m app.typesense.reindex --products`"
            )
        else:
            logger.info("products.room_rank_.*: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить products.room_rank_.*: {e}")

    # Скидка компании (NEC-612): процент, цена до неё и момент окончания. Те же
    # определения, что в COLLECTIONS: там они действуют только на новую
    # коллекцию, а существующей поля дописываются здесь. Реиндекс не нужен:
    # до первой скидки этих полей нет ни у кого, а постановка скидки сама
    # переиндексирует каталог компании.
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        wanted = [
            {"name": "company_discount_percent", "type": "int32", "optional": True, "facet": True},
            {"name": "price_before_company_discount", "type": "float", "optional": True, "index": False},
            {"name": "company_discount_ends_at", "type": "int64", "optional": True, "index": False},
        ]
        new_fields = [f for f in wanted if f["name"] not in existing]
        if new_fields:
            client.collections["products"].update({"fields": new_fields})
            logger.info(f"products: поля скидки компании добавлены — {[f['name'] for f in new_fields]}")
        else:
            logger.info("products: поля скидки компании уже существуют, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить поля скидки компании в products: {e}")

    # products.search_text — категория + бренд + характеристики одной строкой
    # для поиска товаров с «техническими» названиями.
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "search_text" not in existing:
            client.collections["products"].update({
                "fields": [
                    {"name": "search_text", "type": "string", "optional": True, "locale": "ru"},
                ]
            })
            logger.info("products.search_text: поле добавлено")
        else:
            logger.info("products.search_text: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить products.search_text: {e}")

    # products.is_nationwide — товар компании, работающей по всей России.
    # Нужно для фильтра выдачи по городу: (city_ids:=<город> || is_nationwide:true).
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "is_nationwide" not in existing:
            client.collections["products"].update({
                "fields": [
                    {"name": "is_nationwide", "type": "bool", "facet": True, "optional": True},
                ]
            })
            logger.info("products.is_nationwide: поле добавлено")
        else:
            logger.info("products.is_nationwide: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить products.is_nationwide: {e}")

    # products.quantity / products.in_stock — остаток товара и признак «можно
    # заказать». Значения не выводятся из уже сохранённых документов: до полного
    # реиндекса товаров quantity пустой, а in_stock отсутствует, то есть фильтр
    # наличия отсечёт вообще всё. Реиндекс обязателен сразу после добавления.
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        new_fields = []
        if "quantity" not in existing:
            new_fields.append(
                {"name": "quantity", "type": "float", "optional": True, "facet": True}
            )
        if "in_stock" not in existing:
            new_fields.append(
                {"name": "in_stock", "type": "bool", "facet": True, "optional": True}
            )
        if new_fields:
            client.collections["products"].update({"fields": new_fields})
            logger.info(
                "products: добавлены поля %s — требуется "
                "`python -m app.typesense.reindex --products`",
                [f["name"] for f in new_fields],
            )
        else:
            logger.info("products.quantity/in_stock: поля уже существуют, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить products.quantity/in_stock: {e}")

    # products.unit — единица измерения («шт», «м²», «кг»). Значение не выводится
    # из уже сохранённых документов: до полного реиндекса товаров поле пустое, и
    # витрина покажет остаток без единицы. Реиндекс обязателен после добавления.
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "unit" not in existing:
            client.collections["products"].update({
                "fields": [
                    {"name": "unit", "type": "string", "optional": True, "facet": True},
                ]
            })
            logger.info(
                "products.unit: поле добавлено — требуется "
                "`python -m app.typesense.reindex --products`"
            )
        else:
            logger.info("products.unit: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить products.unit: {e}")

    # products.source_category_norm — папка поставщика. Реиндекс не обязателен:
    # поле появляется в документах по мере синков, до того фильтр по папке
    # просто ничего не находит.
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "source_category_norm" not in existing:
            client.collections["products"].update({
                "fields": [
                    {"name": "source_category_norm", "type": "string", "optional": True},
                ]
            })
            logger.info("products.source_category_norm: поле добавлено")
        else:
            logger.info("products.source_category_norm: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить products.source_category_norm: {e}")

    # products.share_url — готовая share-ссылка карточки. Значение считается из
    # id при сборке документа, а не выводится из уже сохранённых документов:
    # до полного реиндекса товаров поле пустое и витрина не получит ссылку.
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "share_url" not in existing:
            client.collections["products"].update({
                "fields": [
                    {"name": "share_url", "type": "string", "optional": True, "index": False},
                ]
            })
            logger.info(
                "products.share_url: поле добавлено — требуется "
                "`python -m app.typesense.reindex --products`"
            )
        else:
            logger.info("products.share_url: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить products.share_url: {e}")

    # image_urls / image_thumbnails — все картинки объекта массивом рядом с
    # главной, которая остаётся в своём поле нетронутой. В уже сохранённых
    # документах массивов нет: добавление поля документы не переписывает, а
    # взять картинки из индекса неоткуда — они приходят из БД. До реиндекса
    # галерея пуста, и клиент должен уметь показать одну главную картинку.
    for collection in ("products", "projects"):
        try:
            schema = client.collections[collection].retrieve()
            existing = {f["name"] for f in schema.get("fields", [])}
            new_fields = [
                {"name": name, "type": "string[]", "optional": True, "index": False}
                for name in ("image_urls", "image_thumbnails")
                if name not in existing
            ]
            if new_fields:
                client.collections[collection].update({"fields": new_fields})
                logger.info(
                    "%s: добавлены поля %s — требуется `python -m app.typesense.reindex --%s`",
                    collection,
                    [f["name"] for f in new_fields],
                    collection,
                )
            else:
                logger.info(
                    "%s.image_urls/image_thumbnails: поля уже существуют, пропускаем",
                    collection,
                )
        except Exception as e:
            logger.warning(f"Не удалось добавить {collection}.image_urls/image_thumbnails: {e}")

    try:
        schema = client.collections["projects"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        new_fields = []
        if "created_by_admin" not in existing:
            new_fields.append(
                {"name": "created_by_admin", "type": "bool", "facet": True, "optional": True}
            )
        # projects.feed_slot — чередование реальных интерьеров с созданными в
        # админке. Значение не выводится из уже сохранённых документов: после
        # добавления поля нужен полный reindex --projects, иначе поле останется
        # пустым и сортировка feed_slot:asc даст произвольный порядок.
        if "feed_slot" not in existing:
            new_fields.append(
                {"name": "feed_slot", "type": "int32", "optional": True, "sort": True}
            )
        if new_fields:
            client.collections["projects"].update({"fields": new_fields})
            logger.info(
                "projects: добавлены поля %s; требуется реиндекс проектов",
                [f["name"] for f in new_fields],
            )
        else:
            logger.info("projects: поля created_by_admin/feed_slot уже существуют, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить поля projects: {e}")

    # Поля авторства карточки статьи.
    try:
        schema = client.collections["articles"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        new_fields = []
        if "created_by_admin" not in existing:
            new_fields.append(
                {"name": "created_by_admin", "type": "bool", "facet": True, "optional": True}
            )
        if new_fields:
            client.collections["articles"].update({"fields": new_fields})
            logger.info(
                f"articles: поля добавлены — {[field['name'] for field in new_fields]}; "
                "требуется реиндекс статей"
            )
    except Exception as e:
        logger.warning(f"Не удалось добавить поля авторства articles: {e}")

    # Фото автора детальная ручка отдаёт из PostgreSQL. В списочном документе
    # articles оно не требуется, поэтому удаляем поле и из существующей схемы.
    try:
        schema = client.collections["articles"].retrieve()
        if any(
            field["name"] == "specialist_avatar_thumbnail"
            for field in schema.get("fields", [])
        ):
            client.collections["articles"].update(
                {"fields": [{"name": "specialist_avatar_thumbnail", "drop": True}]}
            )
            logger.info("articles: поле specialist_avatar_thumbnail удалено из схемы")
        else:
            logger.info("articles: поля specialist_avatar_thumbnail нет, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось удалить articles.specialist_avatar_thumbnail: {e}")

    # specialists.segments / specialists.priority_rank — сегменты (премиум/бизнес/
    # стандарт) и кураторский приоритет в выдаче.
    try:
        schema = client.collections["specialists"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        new_fields = []
        if "segments" not in existing:
            new_fields.append({"name": "segments", "type": "string[]", "facet": True, "optional": True})
        if "priority_rank" not in existing:
            new_fields.append({"name": "priority_rank", "type": "int32", "optional": True, "sort": True})
        if new_fields:
            client.collections["specialists"].update({"fields": new_fields})
            logger.info(f"specialists: поля добавлены — {[f['name'] for f in new_fields]}")
        else:
            logger.info("specialists.segments/priority_rank: поля уже существуют, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить поля specialists.segments/priority_rank: {e}")

    # specialists.availability_* / busy_until — занятость мастера. Добавление
    # поля документы не переписывает: до `reindex --specialists` сортировать по
    # availability_rank нельзя, поэтому пресет меняется только после реиндекса.
    try:
        schema = client.collections["specialists"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        wanted = [
            {"name": "availability_rank", "type": "int32", "facet": True, "optional": True, "sort": True},
            {"name": "availability_state", "type": "string", "facet": True, "optional": True},
            {"name": "busy_until", "type": "int64", "optional": True, "index": False},
            {"name": "works_text", "type": "string", "optional": True, "locale": "ru", "stem": True},
            {"name": "work_ids", "type": "int32[]", "facet": True, "optional": True},
            {"name": "priced_works_count", "type": "int32", "optional": True, "sort": True},
        ]
        new_fields = [f for f in wanted if f["name"] not in existing]
        if new_fields:
            client.collections["specialists"].update({"fields": new_fields})
            logger.info(f"specialists: поля добавлены — {[f['name'] for f in new_fields]}")
        else:
            logger.info("specialists.availability_*: поля уже существуют, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить поля specialists.availability_*: {e}")

    # companies.priority_rank — кураторский приоритет в выдаче.
    try:
        schema = client.collections["companies"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "priority_rank" not in existing:
            client.collections["companies"].update({
                "fields": [
                    {"name": "priority_rank", "type": "int32", "optional": True, "sort": True},
                ]
            })
            logger.info("companies.priority_rank: поле добавлено")
        else:
            logger.info("companies.priority_rank: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить companies.priority_rank: {e}")

    # products.company_priority_rank — приоритет компании, денормализованный в товар.
    # Позволяет строить «мозаику компаний» через диверсификацию выдачи Typesense (MMR)
    # без отдельного запроса в companies за приоритетами (N+1).
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "company_priority_rank" not in existing:
            client.collections["products"].update({
                "fields": [
                    {"name": "company_priority_rank", "type": "int32", "optional": True, "sort": True},
                ]
            })
            logger.info("products.company_priority_rank: поле добавлено")
        else:
            logger.info("products.company_priority_rank: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить products.company_priority_rank: {e}")

    # products.feed_rank — порядок в листинге и ленте «Рекомендуем» (NEC-449).
    # В отличие от stem-миграций ниже, значение поля не выводится из уже
    # сохранённых документов — после добавления обязателен полный реиндекс
    # товаров, иначе поле останется пустым и сортировка feed_rank:asc даст
    # произвольный порядок.
    try:
        schema = client.collections["products"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        if "feed_rank" not in existing:
            client.collections["products"].update({
                "fields": [
                    {"name": "feed_rank", "type": "float", "optional": True, "sort": True},
                ]
            })
            logger.info(
                "products.feed_rank: поле добавлено — требуется "
                "`python -m app.typesense.reindex --products`"
            )
        else:
            logger.info("products.feed_rank: поле уже существует, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить products.feed_rank: {e}")

    # video_posts.* — поля кабинета автора. Появились вместе с удалением
    # списочной ручки GET /video-posts/me: свои видео автор теперь получает
    # только из Typesense, значит карточку рисовать нечем без статуса,
    # флагов публикации, прогресса и текста ошибки.
    try:
        schema = client.collections["video_posts"].retrieve()
        existing = {f["name"] for f in schema.get("fields", [])}
        new_fields = []
        if "status" not in existing:
            new_fields.append({"name": "status", "type": "string", "facet": True})
        if "is_verified" not in existing:
            new_fields.append({"name": "is_verified", "type": "bool", "facet": True})
        if "is_active" not in existing:
            new_fields.append({"name": "is_active", "type": "bool", "facet": True})
        if "progress_percent" not in existing:
            new_fields.append({"name": "progress_percent", "type": "int32", "optional": True})
        if "error_message" not in existing:
            new_fields.append(
                {"name": "error_message", "type": "string", "optional": True, "index": False}
            )
        # Пропорции ролика и share-ссылка (миграция 152). Здесь же, а не отдельным
        # блоком: тот же приём «добавить в существующую коллекцию то, что уже есть
        # в COLLECTIONS», и после него нужен тот же reindex --video-posts.
        if "width" not in existing:
            new_fields.append({"name": "width", "type": "int32", "optional": True})
        if "height" not in existing:
            new_fields.append({"name": "height", "type": "int32", "optional": True})
        if "share_code" not in existing:
            new_fields.append(
                {"name": "share_code", "type": "string", "facet": True, "optional": True}
            )
        if "share_url" not in existing:
            new_fields.append(
                {"name": "share_url", "type": "string", "optional": True, "index": False}
            )
        # Автор карточки. Тот же приём и тот же обязательный reindex после.
        if "author_name" not in existing:
            new_fields.append(
                {"name": "author_name", "type": "string", "facet": True,
                 "optional": True, "locale": "ru"}
            )
        if "author_avatar_url" not in existing:
            new_fields.append(
                {"name": "author_avatar_url", "type": "string", "optional": True, "index": False}
            )
        if new_fields:
            client.collections["video_posts"].update({"fields": new_fields})
            logger.info(
                f"video_posts: поля добавлены — {[f['name'] for f in new_fields]}; "
                "требуется `python -m app.typesense.reindex --video-posts`"
            )
        else:
            logger.info("video_posts: поля кабинета уже существуют, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось добавить поля video_posts: {e}")

    # video_posts.hls_master_url — снос поля из уже созданной коллекции.
    # Адрес плейлиста выдаёт только GET /video-posts/{id}/playlist, чтобы
    # запуск плеера проходил через одну серверную точку (см. схему выше).
    # Отдельным шагом, а не правкой COLLECTIONS: свежая коллекция создаётся
    # уже без поля, а существующей нужен явный drop — update() иначе оставит
    # его в схеме навсегда, и документы продолжат его отдавать.
    try:
        schema = client.collections["video_posts"].retrieve()
        if any(f["name"] == "hls_master_url" for f in schema.get("fields", [])):
            client.collections["video_posts"].update(
                {"fields": [{"name": "hls_master_url", "drop": True}]}
            )
            logger.info("video_posts: поле hls_master_url удалено из схемы")
        else:
            logger.info("video_posts: поля hls_master_url нет, пропускаем")
    except Exception as e:
        logger.warning(f"Не удалось удалить video_posts.hls_master_url: {e}")

    # stem=true для русских текстовых полей — иначе «диваны» не находит «Диван»
    # (Typesense ищет по префиксу последнего токена, «диваны» короче «диван» не бывает).
    # collections.update() не умеет менять свойства УЖЕ существующего поля — только
    # добавлять новые. Единственный способ поменять stem у существующего поля — это
    # drop + повторное добавление того же имени в одном вызове update(); Typesense
    # переиндексирует поле по уже сохранённым значениям документов (store: true),
    # реимпорт документов не требуется.
    _STEM_MIGRATIONS: dict[str, list[dict]] = {
        "products": [
            {"name": "name", "type": "string", "locale": "ru", "stem": True},
            {"name": "description", "type": "string", "optional": True, "locale": "ru", "stem": True},
            {"name": "search_text", "type": "string", "optional": True, "locale": "ru", "stem": True},
            # facet=True обязателен: поле фасетное, без него отвалятся фасеты и
            # filter_by category_name:=... после drop+re-add.
            {"name": "category_name", "type": "string", "facet": True, "locale": "ru", "stem": True},
        ],
        "specialists": [
            {"name": "full_name", "type": "string", "locale": "ru", "stem": True},
            {"name": "about", "type": "string", "optional": True, "locale": "ru", "stem": True},
        ],
        "catalog": [
            {"name": "name", "type": "string", "locale": "ru", "stem": True},
        ],
        "projects": [
            {"name": "name", "type": "string", "locale": "ru", "stem": True},
            {"name": "description", "type": "string", "optional": True, "locale": "ru", "stem": True},
        ],
        "companies": [
            {"name": "name", "type": "string", "locale": "ru", "stem": True},
            {"name": "description", "type": "string", "optional": True, "locale": "ru", "stem": True},
        ],
    }
    for collection_name, field_specs in _STEM_MIGRATIONS.items():
        try:
            schema = client.collections[collection_name].retrieve()
            existing = {f["name"]: f for f in schema.get("fields", [])}
            to_migrate = [f for f in field_specs if not existing.get(f["name"], {}).get("stem")]
            if to_migrate:
                update_fields = []
                for f in to_migrate:
                    update_fields.append({"name": f["name"], "drop": True})
                    update_fields.append(f)
                client.collections[collection_name].update({"fields": update_fields})
                logger.info(f"{collection_name}: stem=true применён к полям {[f['name'] for f in to_migrate]}")
            else:
                logger.info(f"{collection_name}: stem=true уже применён ко всем полям, пропускаем")
        except Exception as e:
            logger.warning(f"Не удалось применить stem=true для {collection_name}: {e}")


def drop_collections() -> None:
    client = get_typesense_admin_client()

    # Сначала удаляем правила аналитики (они ссылаются на коллекции)
    for rule in ANALYTICS_RULES:
        try:
            client.analytics.rules[rule["name"]].delete()
            logger.info(f"Правило аналитики '{rule['name']}' удалено")
        except Exception:
            logger.info(f"Правило аналитики '{rule['name']}' не существует, пропускаем")

    for schema in COLLECTIONS:
        name = schema["name"]
        try:
            client.collections[name].delete()
            logger.info(f"Коллекция '{name}' удалена")
        except Exception:
            logger.info(f"Коллекция '{name}' не существует, пропускаем")


if __name__ == "__main__":
    import sys
    if "--drop" in sys.argv:
        drop_collections()
    elif "--drop-recreate" in sys.argv:
        drop_collections()
        setup_collections()
    elif "--update-fields" in sys.argv:
        update_collection_fields()
    else:
        setup_collections()
