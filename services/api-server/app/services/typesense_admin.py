"""
Сервис управления Typesense для admin-эндпоинтов.

Оркестрирует drop/create коллекций и полную переиндексацию,
переиспользуя существующие функции из app.typesense.
"""
from __future__ import annotations

import asyncio
import time

import asyncpg

import app.typesense.reindex as _reindex_module
from app.models.typesense_admin import (
    ALL_COLLECTIONS,
    REINDEXABLE_COLLECTIONS,
    CollectionReindexResult,
    CollectionSetupResult,
    ReindexCollectionProgress,
    ReindexJobStatus,
    TypesenseReindexResponse,
    TypesenseSetupResponse,
)
from app.typesense.client import get_typesense_client
from app.typesense.setup_collections import COLLECTIONS as COLLECTION_SCHEMAS
from app.utils.logging import get_logger

logger = get_logger("services.typesense_admin")

# Индекс схем по имени для быстрого поиска
_SCHEMA_BY_NAME: dict[str, dict] = {s["name"]: s for s in COLLECTION_SCHEMAS}

# Маппинг имя коллекции → имя функции в модуле reindex
# Используем имена (строки), а не прямые ссылки, чтобы mock.patch работал корректно
_REINDEX_FUNC_NAMES: dict[str, str] = {
    "products":    "reindex_products",
    "specialists": "reindex_specialists",
    "catalog":     "reindex_catalog",
    "projects":    "reindex_projects",
    "articles":    "reindex_articles",
    "companies":   "reindex_companies",
    "orders":      "reindex_orders",
    "video_posts": "reindex_video_posts",
}


class TypesenseAdminService:
    """
    Сервис управления Typesense.

    Принимает asyncpg.Pool через конструктор — он используется функциями
    переиндексации для выборки данных из PostgreSQL.
    """

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    # ─── Setup collections ────────────────────────────────────────────────────

    async def setup_collections(
        self,
        collections: list[str] | None,
    ) -> TypesenseSetupResponse:
        """
        Пересоздаёт указанные коллекции (drop + create).

        Если collections is None — пересоздаёт все коллекции.
        Возвращает постатейный результат по каждой коллекции.
        """
        target_names: list[str] = collections if collections is not None else ALL_COLLECTIONS
        logger.info(f"Запуск пересоздания коллекций: {target_names}")

        client = get_typesense_client()
        results: list[CollectionSetupResult] = []

        for name in target_names:
            result = await self._recreate_single_collection(client, name)
            results.append(result)

        total_success = sum(1 for r in results if r.success)
        total_errors = len(results) - total_success

        logger.info(
            f"Пересоздание коллекций завершено: "
            f"{total_success} успешно, {total_errors} ошибок"
        )
        return TypesenseSetupResponse(
            results=results,
            total_success=total_success,
            total_errors=total_errors,
        )

    async def _recreate_single_collection(
        self,
        client,
        name: str,
    ) -> CollectionSetupResult:
        """Drop + create для одной коллекции. Изолирует ошибки."""
        schema = _SCHEMA_BY_NAME.get(name)
        if schema is None:
            # popular_queries не имеет схемы в COLLECTION_SCHEMAS — не должно случиться
            # при корректной валидации модели, но защищаемся явно
            logger.error(f"[{name}] Схема не найдена — коллекция пропущена")
            return CollectionSetupResult(
                collection=name,
                success=False,
                error="Схема коллекции не найдена в конфигурации",
            )

        # Drop (игнорируем отсутствие коллекции — это нормально при первом запуске)
        try:
            await asyncio.to_thread(client.collections[name].delete)
            logger.info(f"[{name}] Коллекция удалена")
        except Exception as e:
            # TypeScript SDK бросает ObjectNotFound — обрабатываем как info, не error
            logger.info(f"[{name}] Коллекция не существует или уже удалена: {e}")

        # Create
        try:
            await asyncio.to_thread(client.collections.create, schema)
            logger.info(f"[{name}] Коллекция создана")
            return CollectionSetupResult(collection=name, success=True)
        except Exception as e:
            logger.error(f"[{name}] Ошибка создания коллекции: {e}")
            return CollectionSetupResult(
                collection=name,
                success=False,
                error=str(e),
            )

    # ─── Reindex ──────────────────────────────────────────────────────────────

    async def reindex(
        self,
        collections: list[str] | None,
        job: ReindexJob | None = None,
    ) -> TypesenseReindexResponse:
        """
        Выполняет полную переиндексацию указанных коллекций из PostgreSQL.

        Если collections is None — переиндексирует все четыре индексируемые коллекции.
        Работает синхронно (awaits каждую коллекцию последовательно) и возвращает
        итоговые счётчики. Это сделано намеренно — операция является
        административной и критичной; немедленный детальный результат ценнее
        быстрого возврата без обратной связи.

        Каждая функция переиндексации использует asyncio.to_thread для
        Typesense I/O и не блокирует event loop.

        `job` — необязательный наблюдатель за ходом: его ведёт фоновая работа,
        которую опрашивает пульт в админке. Отдельной реализации у неё нет
        намеренно: цикл по коллекциям здесь один, и вторая его копия разошлась
        бы с этой на первой же правке порядка или обработки ошибок.
        """
        target_names: list[str] = (
            collections if collections is not None else REINDEXABLE_COLLECTIONS
        )
        logger.info(f"Запуск переиндексации коллекций: {target_names}")

        results: list[CollectionReindexResult] = []

        for name in target_names:
            func_name = _REINDEX_FUNC_NAMES.get(name)
            if func_name is None:
                logger.error(f"[{name}] Функция переиндексации не найдена — пропуск")
                results.append(CollectionReindexResult(collection=name, indexed=0, errors=0))
                if job is not None:
                    job.collection_failed(name, "Функция переиндексации не найдена")
                continue

            # Берём функцию через модуль в runtime, чтобы unittest.mock.patch
            # мог корректно подменять её в тестах
            reindex_fn = getattr(_reindex_module, func_name)

            logger.info(f"[{name}] Начало переиндексации")
            # Ход передаётся только когда за ним кто-то следит: старые вызовы
            # (командная строка, синхронная ручка) зовут функцию как раньше, с
            # одним аргументом, и подменённые в тестах двойники тоже.
            extra = {"on_progress": job.progress_for(name)} if job is not None else {}
            if job is not None:
                job.collection_started(name)
            try:
                ok, errors = await reindex_fn(self._pool, **extra)
                results.append(CollectionReindexResult(collection=name, indexed=ok, errors=errors))
                logger.info(f"[{name}] Переиндексация завершена: {ok} ок, {errors} ошибок")
                if job is not None:
                    job.collection_finished(name, indexed=ok, errors=errors)
            except Exception as e:
                logger.error(f"[{name}] Критическая ошибка переиндексации: {e}")
                results.append(CollectionReindexResult(collection=name, indexed=0, errors=-1))
                if job is not None:
                    job.collection_failed(name, str(e))

        total_indexed = sum(r.indexed for r in results)
        total_errors = sum(r.errors for r in results if r.errors > 0)

        logger.info(
            f"Переиндексация завершена: "
            f"{total_indexed} проиндексировано, {total_errors} ошибок"
        )
        return TypesenseReindexResponse(
            results=results,
            total_indexed=total_indexed,
            total_errors=total_errors,
        )


# ─── Фоновая переиндексация ───────────────────────────────────────────────────

class ReindexJob:
    """Одна фоновая переиндексация на процесс.

    Зачем фоном. Полная переиндексация товаров идёт минутами, а nginx держит
    `/api/` с `proxy_read_timeout 30s`: синхронный вызов возвращал бы 504
    ровно в тот момент, когда работа в самом разгаре, и пульт показывал бы
    отказ поверх идущей работы. Поэтому запуск отвечает сразу, а ход забирают
    опросом.

    Состояние живёт в памяти процесса. Это осознанно и опирается на то, что
    api-server поднят одним воркером (Dockerfile: `uvicorn` без `--workers`):
    опрос попадает в тот же процесс, что и запуск. Появятся воркеры — состояние
    придётся унести в Redis, и это будет видно сразу: статус начнёт отвечать
    `idle` через раз.

    Работа одна: вторая поверх идущей отказывается запускаться. Две
    переиндексации одной коллекции разом это не про скорость, а про два
    конкурирующих потока upsert'ов в один индекс.
    """

    def __init__(self) -> None:
        self._state = ReindexJobStatus(status="idle")
        self._task: asyncio.Task | None = None

    # ─── Чтение ───────────────────────────────────────────────────────────────

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def status(self) -> ReindexJobStatus:
        """Снимок состояния. Копия, чтобы вызывающий не правил живую работу."""
        return self._state.model_copy(deep=True)

    # ─── Запуск ───────────────────────────────────────────────────────────────

    def start(
        self,
        service: TypesenseAdminService,
        collections: list[str] | None,
        started_by: str | None = None,
    ) -> ReindexJobStatus:
        """Ставит работу в фон и сразу возвращает её первое состояние."""
        names: list[str] = (
            collections if collections is not None else REINDEXABLE_COLLECTIONS
        )
        self._state = ReindexJobStatus(
            status="running",
            collections=[
                ReindexCollectionProgress(collection=name, status="pending")
                for name in names
            ],
            started_at=time.time(),
            started_by=started_by,
        )
        # Ссылку держит сам объект: у задачи без ссылки сборщик мусора вправе
        # забрать её на полпути.
        self._task = asyncio.create_task(self._run(service, names))
        return self.status()

    async def _run(self, service: TypesenseAdminService, names: list[str]) -> None:
        try:
            result = await service.reindex(names, job=self)
            self._state.total_indexed = result.total_indexed
            self._state.total_errors = result.total_errors
            self._state.status = "done"
        except Exception as e:
            # Сюда доходит только то, что не поймал цикл по коллекциям: он
            # изолирует падение каждой из них сам.
            logger.error(f"Фоновая переиндексация сорвалась: {e}")
            self._state.status = "failed"
        finally:
            self._state.finished_at = time.time()

    # ─── Наблюдение за ходом (зовёт TypesenseAdminService.reindex) ─────────────

    def _row(self, name: str) -> ReindexCollectionProgress | None:
        for row in self._state.collections:
            if row.collection == name:
                return row
        return None

    def collection_started(self, name: str) -> None:
        row = self._row(name)
        if row is not None:
            row.status = "running"

    def progress_for(self, name: str):
        """Обратный вызов для одной коллекции: (сделано, всего)."""

        def _on_progress(done: int, total: int) -> None:
            row = self._row(name)
            if row is not None:
                row.done = done
                row.total = total

        return _on_progress

    def collection_finished(self, name: str, indexed: int, errors: int) -> None:
        row = self._row(name)
        if row is not None:
            row.status = "done"
            row.indexed = indexed
            row.errors = errors
            # Выборка могла оказаться пустой: тогда отметки хода не было вовсе,
            # и «всего» честнее взять из итога, чем оставить «не считали».
            if row.total is None:
                row.total = indexed + errors

    def collection_failed(self, name: str, error: str) -> None:
        row = self._row(name)
        if row is not None:
            row.status = "failed"
            row.error = error


# Одна работа на процесс — см. про воркеры в докстроке класса.
_JOB = ReindexJob()


def get_reindex_job() -> ReindexJob:
    return _JOB
