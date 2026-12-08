"""Pydantic-модели для admin-эндпоинтов управления Typesense."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

# Все известные коллекции. Список обязан совпадать со схемами в
# app/typesense/setup_collections.py: имя, которого там нет, доедет до
# пересоздания и вернётся ошибкой «схема не найдена».
ALL_COLLECTIONS: list[str] = [
    "products",
    "specialists",
    "catalog",
    "projects",
    "articles",
    "companies",
    "video_posts",
    "popular_queries",
    "search_suggestions",
    "no_hits_queries",
    "no_hits_products",
    "no_hits_specialists",
    "no_hits_catalog",
    "no_hits_projects",
]

# Коллекции, для которых существует полная переиндексация из БД. Ровно те, у
# которых есть функция в app/typesense/reindex.py: лишнее имя здесь роняет
# запрос AttributeError'ом, а не отвечает отказом.
REINDEXABLE_COLLECTIONS: list[str] = [
    "products",
    "specialists",
    "catalog",
    "projects",
    "articles",
    "companies",
    "video_posts",
]


# ─── Setup-collections ────────────────────────────────────────────────────────

class TypesenseSetupRequest(BaseModel):
    """Запрос на пересоздание коллекций Typesense (drop + create)."""

    collections: list[str] | None = Field(
        default=None,
        description=(
            "Список коллекций для пересоздания. "
            f"Допустимые значения: {ALL_COLLECTIONS}. "
            "Если не указан — пересоздаются все коллекции."
        ),
    )

    @field_validator("collections")
    @classmethod
    def validate_collections(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        if not v:
            raise ValueError("Список коллекций не может быть пустым")
        unknown = set(v) - set(ALL_COLLECTIONS)
        if unknown:
            raise ValueError(
                f"Неизвестные коллекции: {sorted(unknown)}. "
                f"Допустимые: {ALL_COLLECTIONS}"
            )
        return v


class CollectionSetupResult(BaseModel):
    """Результат пересоздания одной коллекции."""

    collection: str
    success: bool
    error: str | None = None


class TypesenseSetupResponse(BaseModel):
    """Ответ на запрос пересоздания коллекций."""

    results: list[CollectionSetupResult]
    total_success: int
    total_errors: int


# ─── Reindex ──────────────────────────────────────────────────────────────────

class TypesenseReindexRequest(BaseModel):
    """Запрос на полную переиндексацию данных из PostgreSQL в Typesense."""

    collections: list[str] | None = Field(
        default=None,
        description=(
            "Список коллекций для переиндексации. "
            f"Допустимые значения: {REINDEXABLE_COLLECTIONS}. "
            "Если не указан — переиндексируются все коллекции."
        ),
    )

    @field_validator("collections")
    @classmethod
    def validate_collections(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        if not v:
            raise ValueError("Список коллекций не может быть пустым")
        unknown = set(v) - set(REINDEXABLE_COLLECTIONS)
        if unknown:
            raise ValueError(
                f"Неизвестные или непереиндексируемые коллекции: {sorted(unknown)}. "
                f"Допустимые: {REINDEXABLE_COLLECTIONS}"
            )
        return v


class CollectionReindexResult(BaseModel):
    """Результат переиндексации одной коллекции."""

    collection: str
    indexed: int
    errors: int


class TypesenseReindexResponse(BaseModel):
    """Ответ на запрос переиндексации."""

    results: list[CollectionReindexResult]
    total_indexed: int
    total_errors: int


# ─── Фоновая переиндексация ───────────────────────────────────────────────────

class ReindexCollectionProgress(BaseModel):
    """Ход одной коллекции внутри работы."""

    collection: str
    # pending — ещё не начинали, running — идёт, done — закончена, failed — упала
    status: str
    # Сколько документов отправлено и сколько их всего. `total` = None означает
    # «ещё не считали»: выборка из PostgreSQL делается один раз в начале
    # коллекции, и до неё числа нет. Ноль здесь означал бы «нечего индексировать»,
    # то есть другой факт.
    done: int = 0
    total: int | None = None
    indexed: int = 0
    errors: int = 0
    error: str | None = None


class ReindexJobStatus(BaseModel):
    """Снимок фоновой переиндексации.

    Работа живёт в памяти процесса, поэтому история сюда не попадает: после
    перезапуска api-server статус снова `idle`. Для пульта этого достаточно —
    он отвечает на вопрос «идёт ли сейчас и докуда дошло», а не «что было в
    прошлый вторник».
    """

    # idle — с запуска процесса ничего не запускали, running — идёт,
    # done — закончена, failed — сорвалась целиком
    status: str
    collections: list[ReindexCollectionProgress] = Field(default_factory=list)
    # Отметки времени в секундах epoch: часовой пояс выбирает браузер.
    started_at: float | None = None
    finished_at: float | None = None
    started_by: str | None = None
    total_indexed: int = 0
    total_errors: int = 0
