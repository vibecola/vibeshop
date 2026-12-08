"""Сервис генерации временных Scoped Search Keys для Typesense и маппинга атрибутов."""
import asyncio
import base64
import hashlib
import hmac
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

from app.config import settings
from app.redis import SafeRedis
from app.repositories.search import SearchRepository
from app.typesense.transliterate import attr_key_to_field

_ATTR_LABELS_CACHE_KEY = "search:attr_labels"
_ATTR_LABELS_CACHE_TTL = 3600  # 1 час

# Отдельный пул для фоновых Typesense-вызовов /search/log — не дефолтный
# ThreadPoolExecutor интерпретатора, который используют Argon2 (app/utils/security.py)
# и PIL-обработка изображений (app/clients/s3.py): без изоляции поток
# неаутентифицированных запросов на логирование мог бы забить очередь входа/загрузок.
_LOG_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="search-log")

_LOG_DEDUP_TTL_SECONDS = 60  # один и тот же q с одного IP учитываем раз в минуту


class SearchKeyService:
    EXPIRES_IN_SECONDS = 3600  # 1 час

    def _build_scoped_key(self, params: dict) -> dict:
        """Генерирует Scoped Key из переданных params. Поле expires_at должно быть в params."""
        # Только search-only ключ. Раньше был фолбэк на TYPESENSE_API_KEY (admin),
        # из-за которого при пустом search-ключе scoped-ключи молча наследовали
        # права на запись. Теперь падаем явно — писать в Typesense scoped-ключ
        # не должен уметь никогда.
        master_key = settings.TYPESENSE_SEARCH_KEY
        if not master_key:
            raise RuntimeError(
                "TYPESENSE_SEARCH_KEY не задан — scoped-ключи не выпускаются"
            )

        # Генерация Scoped Key вручную для ускорения (~1ms vs ~300ms импорта typesense.Client)
        params_json = json.dumps(params)
        digest = base64.b64encode(
            hmac.new(
                master_key.encode('utf-8'),
                params_json.encode('utf-8'),
                hashlib.sha256
            ).digest()
        ).decode('utf-8')
        key_prefix = master_key[:4]
        raw_scoped_key = f"{digest}{key_prefix}{params_json}"
        scoped_key = base64.b64encode(raw_scoped_key.encode('utf-8')).decode('utf-8')

        node_url = settings.TYPESENSE_PUBLIC_URL or (
            f"{settings.TYPESENSE_PROTOCOL}://{settings.TYPESENSE_HOST}:{settings.TYPESENSE_PORT}"
        )
        return {"key": scoped_key, "expires_at": params["expires_at"], "node_url": node_url}

    def generate_scoped_key(
        self,
        user_role: str | None = None,
        company_id: int | None = None,
        specialist_id: int | None = None,
    ) -> dict:
        """
        Генерирует временный Scoped Search Key на 1 час.

        Фильтр зависит от роли:
        - company + company_id → filter_by: company_id:=<X>
        - specialist + specialist_id → filter_by: specialist_id:=<Y>
        - иначе → filter_by: is_public:true
        """
        if user_role == "company" and company_id is not None:
            filter_by = f"company_id:={company_id}"
        elif user_role == "specialist" and specialist_id is not None:
            filter_by = f"specialist_id:={specialist_id}"
        else:
            filter_by = "is_public:true"

        params = {
            'expires_at': int(time.time()) + self.EXPIRES_IN_SECONDS,
            'filter_by': filter_by,
        }
        return self._build_scoped_key(params)

    def generate_widget_key(self) -> dict:
        """
        Генерирует временный Scoped Search Key для виджетов (специалисты, компании).

        Ограничения:
        - filter_by: is_public:true
        - limit_hits: 20 (максимум 20 результатов на запрос)

        Предназначен для виджетов главной страницы — не позволяет делать
        произвольный поиск с большим количеством результатов.
        """
        params = {
            'expires_at': int(time.time()) + self.EXPIRES_IN_SECONDS,
            'filter_by': 'is_public:true',
            'limit_hits': 20,
        }
        return self._build_scoped_key(params)

    def generate_video_author_key(self, author_type: str, author_id: int) -> dict:
        """Ключ для экрана «мои видео»: фильтр по автору вместо is_public.

        Отдельный ключ, а не ветка в generate_scoped_key, потому что фильтр
        scoped-ключа Typesense применяется ко ВСЕМ коллекциям, в которые с ним
        ходят: `author_type`/`author_id` есть только у video_posts, и поиск
        товаров с этим ключом упал бы на несуществующем поле. Клиент должен
        использовать его исключительно для коллекции video_posts.

        Ключ показывает и неопубликованные видео — в этом весь смысл: свои
        ролики автор видит на любой стадии транскода. Чужие не показывает:
        author_id зашит в подпись, подменить его на клиенте нельзя.
        """
        params = {
            'expires_at': int(time.time()) + self.EXPIRES_IN_SECONDS,
            'filter_by': f"author_type:={author_type} && author_id:={author_id}",
        }
        return self._build_scoped_key(params)

    def generate_admin_key(self) -> dict:
        """
        Генерирует временный Scoped Search Key на 1 час без фильтрации.

        Ключ видит все документы (включая is_public:false), но только на чтение
        (наследует права родительского search-only ключа).
        Предназначен для Typesense Dashboard и отладки.
        """
        params = {'expires_at': int(time.time()) + self.EXPIRES_IN_SECONDS}
        return self._build_scoped_key(params)


class SearchService:
    def __init__(self, repo: SearchRepository, redis: SafeRedis):
        self.repo = repo
        self.redis = redis

    async def get_attr_labels(self) -> dict[str, str]:
        """
        Возвращает маппинг {поле_typesense → русское_название}.
        Пример: {"attr_tsvet": "Цвет", "attr_kollektsiya": "Коллекция"}.

        Читает имена атрибутов из mydb.attributes и строит маппинг
        через attr_key_to_field. Кешируется в Redis на 1 час.
        """
        cached = await self.redis.get(_ATTR_LABELS_CACHE_KEY)
        if cached is not None:
            return json.loads(cached)

        keys = await self.repo.get_distinct_attr_keys()
        labels = {attr_key_to_field(key): key for key in keys}

        await self.redis.set(
            _ATTR_LABELS_CACHE_KEY,
            json.dumps(labels, ensure_ascii=False),
            ex=_ATTR_LABELS_CACHE_TTL,
        )
        return labels


async def invalidate_attr_labels_cache(redis: SafeRedis) -> None:
    """Инвалидирует кеш маппинга атрибутов. Вызывать при создании/переименовании атрибута."""
    await redis.delete(_ATTR_LABELS_CACHE_KEY)


def verify_scoped_key(scoped_key: str) -> bool:
    """Проверяет что Scoped Key был выдан нами и не истёк."""
    # Только search-only ключ (без фолбэка на admin-ключ). Пустой ключ →
    # ни один scoped-ключ не проходит проверку (fail-closed).
    master_key = settings.TYPESENSE_SEARCH_KEY
    if not master_key:
        return False
    try:
        raw = base64.b64decode(scoped_key.encode()).decode()
        digest = raw[:44]
        key_prefix = raw[44:48]
        params_json = raw[48:]

        if key_prefix != master_key[:4]:
            return False

        expected_digest = base64.b64encode(
            hmac.new(
                master_key.encode(),
                params_json.encode(),
                hashlib.sha256,
            ).digest()
        ).decode()

        if not hmac.compare_digest(digest, expected_digest):
            return False

        params = json.loads(params_json)
        if params.get("expires_at", 0) < int(time.time()):
            return False

        return True
    except Exception:
        return False


_POPULAR_QUERY_MAX_WORDS = 6
_POPULAR_QUERY_MIN_LETTERS = 3
_HTML_TAG_RE = re.compile(r"<[^>]*>")
# Буквы, цифры и то, что встречается внутри слов и размеров: «кварц-винил»,
# «60x60», «0,5». Всё остальное — пунктуация хвоста фразы и кавычки.
_POPULAR_QUERY_JUNK_RE = re.compile(r"[^\w\s\-.,×]", re.UNICODE)
_POPULAR_QUERY_EDGE_PUNCT = "-.,× "

# Проверка «запрос хоть что-то находит» — по всем вкладкам экрана поиска, а
# не только по товарам: «архитектор» или «дизайнер» — законные подсказки.
_POPULAR_QUERY_PROBES = (
    ("products", "name,category_name,search_text,brand,company_name"),
    ("specialists", "full_name,specializations,company_name"),
    ("projects", "name,specialist_name"),
    ("companies", "name"),
)


def _same_word(a: str, b: str) -> bool:
    """Одно слово в разных формах: «кровать»/«кровати», «диван»/«диваны».

    Общее начало не короче 4 букв, а различаются только окончания (не больше
    3 букв) — так «плитка» и «плиточный» или «керамогранит» и «керамическая»
    остаются разными словами.
    """
    a, b = a.lower(), b.lower()
    if a == b:
        return True
    common = 0
    for x, y in zip(a, b):
        if x != y:
            break
        common += 1
    return common >= 4 and common >= max(len(a), len(b)) - 3


def normalize_popular_query(q: str) -> str | None:
    """Приводит введённый запрос к виду, в котором его стоит показать подсказкой.

    Сохраняется то, что набрал человек, а не слова, найденные в документе:
    раньше запрос восстанавливался по подсветке первого товара, и в подсказки
    попадали «Стул стулья» (слово из названия плюс слово из категории),
    «Детскую,» (знак после подсветки) и вложенные `<mark>`. Повторы слова, в
    том числе в другой форме («Кровать кровати»), схлопываются, пунктуация по
    краям и разметка выбрасываются.
    Возвращает None, если запрос не годится в подсказку.
    """
    text = _HTML_TAG_RE.sub("", q)
    if "://" in text or text.lower().startswith("www."):
        return None
    text = _POPULAR_QUERY_JUNK_RE.sub(" ", text)
    words: list[str] = []
    for raw in text.split():
        word = raw.strip(_POPULAR_QUERY_EDGE_PUNCT)
        if not word:
            continue
        if any(_same_word(word, kept) for kept in words):
            continue
        words.append(word)
    if not words or len(words) > _POPULAR_QUERY_MAX_WORDS:
        return None
    phrase = " ".join(words).lower()
    if sum(ch.isalpha() for ch in phrase) < _POPULAR_QUERY_MIN_LETTERS:
        return None
    return phrase[0].upper() + phrase[1:]


def popular_query_doc_id(complete_q: str) -> str:
    """id документа popular_queries: один на запрос без учёта регистра."""
    return "log_" + hashlib.sha256(complete_q.lower().encode()).hexdigest()[:16]


def _query_finds_anything(client, q: str) -> bool:
    searches = [
        {
            "collection": collection,
            "q": q,
            "query_by": query_by,
            "per_page": 0,
            "num_typos": 1,
            "prefix": False,
            "filter_by": "is_public:true",
        }
        for collection, query_by in _POPULAR_QUERY_PROBES
    ]
    response = client.multi_search.perform({"searches": searches}, {})
    return any(
        (result.get("found") or 0) > 0 for result in response.get("results", [])
    )


def _resolve_and_upsert_popular_query(q: str) -> None:
    """
    Записывает введённый запрос в popular_queries (count++), если он что-то
    находит хотя бы на одной вкладке поиска. Запрос, который не находит ничего,
    не логируем: подсказка, ведущая в пустую выдачу, хуже отсутствия подсказки.
    """
    from app.typesense.client import get_typesense_client
    from app.utils.logging import get_logger
    logger = get_logger("services.search.log")

    complete_q = normalize_popular_query(q)
    if complete_q is None:
        return

    try:
        client = get_typesense_client()
        if not _query_finds_anything(client, complete_q):
            return
    except Exception:
        logger.exception(f"Ошибка поиска при логировании запроса: {q!r}")
        return

    doc_id = popular_query_doc_id(complete_q)

    try:
        existing = client.collections["popular_queries"].documents[doc_id].retrieve()
        count = existing.get("count", 0) + 1
    except Exception:
        count = 1

    try:
        client.collections["popular_queries"].documents.upsert({
            "id": doc_id,
            "q": complete_q,
            "count": count,
            "is_public": True,
        })
        logger.debug(f"popular_queries upsert: {complete_q!r} count={count}")
    except Exception:
        logger.exception(f"Ошибка upsert в popular_queries: {complete_q!r}")


class SearchLogService:
    def __init__(self, redis: SafeRedis) -> None:
        self._redis = redis

    async def log_query(self, q: str, client_ip: str) -> None:
        """Fire-and-forget логирование поискового запроса в popular_queries.

        Дедупликация по (IP, нормализованный q) в Redis: повторная отправка того же
        запроса с того же адреса в течение _LOG_DEDUP_TTL_SECONDS не порождает
        второй синхронный поход в Typesense. При недоступном Redis set_nx
        fail-open — запрос уходит в работу, как если бы дедупликации не было.
        """
        normalized = q.strip().lower()
        dedup_key = f"search:log_dedup:{client_ip}:{hashlib.sha256(normalized.encode()).hexdigest()[:16]}"
        if not await self._redis.set_nx(dedup_key, "1", ex=_LOG_DEDUP_TTL_SECONDS):
            return

        loop = asyncio.get_event_loop()
        loop.run_in_executor(_LOG_EXECUTOR, _resolve_and_upsert_popular_query, q.strip())
