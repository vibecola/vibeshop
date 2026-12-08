"""Контент удалённого аккаунта: гашение сущностей и файлов, и возврат обоих.

Удаление аккаунта обязано убирать не только карточки, но и **файлы**. Бакет
public-read, ключи детерминированы: строка с `deleted_at` в базе закрывает
витрину, но фотография товара продолжает отдаваться любому, у кого сохранён её
адрес — в мессенджере, в кеше поисковика, в чужом посте. Ровно поэтому файлы
сносит и удаление ролика (`services/video_posts._purge`); здесь то же правило
распространено на весь контент аккаунта.

**Возврат в течение грейса обеспечивает версионирование бакета.** DELETE не
стирает объект, а ставит delete-marker: URL начинает отвечать 404, прежняя
версия лежит до `NoncurrentVersionExpiration`. Восстановление аккаунта снимает
маркеры по их `VersionId` из `mydb.s3_deleted_objects` (миграция 172) — S3
отдаёт этот идентификатор ровно один раз, в ответе на удаление, и хранить его
больше негде.

Два следствия, о которых надо помнить:

* **Срок хранения версий обязан быть больше грейса аккаунта.** Правило
  жизненного цикла ставится `scripts/setup_s3_lifecycle.py --apply --days N
  --versioning`; при `N` меньше `ACCOUNT_DELETE_GRACE_DAYS` (30) аккаунт,
  восстановленный на 29-й день, вернёт карточки без картинок.
* **На бакете без версионирования удаление окончательное** (так же, как у
  роликов). Манифест тогда пишется с пустым `delete_marker_version_id`, и
  восстановление честно сообщает, что возвращать нечего; в лог это попадает в
  момент удаления, а не через месяц.

Сущности гасятся мягко и меткой времени самого аккаунта — почему именно так,
см. `app/repositories/account_content.py`.
"""
import asyncpg

from app.clients import catalog_importer, s3
from app.repositories.account_content import AccountContentRepository
from app.typesense import sync as ts_sync
from app.utils.logging import get_logger

logger = get_logger("services.account_content")


class AccountContentService:
    """Снятие и возврат контента аккаунта: строки в БД + объекты в S3."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool
        self.repo = AccountContentRepository(pool)

    async def strip(
        self,
        *,
        user_id: int,
        company_id: int | None,
        specialist_id: int | None,
        deleted_at,
    ) -> dict:
        """Пометить контент удалённым и убрать его файлы из бакета."""
        rows = await self._soft_delete_rows(company_id, specialist_id, deleted_at)
        entries = await self._delete_media(company_id, specialist_id)
        recorded = await self.repo.record_deleted_objects(user_id, entries)

        without_marker = sum(1 for e in entries if not e.get("delete_marker_version_id"))
        if without_marker:
            # Не «на всякий случай»: это единственный момент, когда видно, что
            # вернуть файлы уже не получится. Через месяц, при восстановлении,
            # выяснять это поздно.
            versioning = await s3.bucket_versioning()
            logger.warning(
                f"Файлы аккаунта {user_id} удалены без возможности возврата: "
                f"{without_marker} объектов, версионирование бакета — {versioning}"
            )

        logger.info(
            f"Контент аккаунта {user_id} снят | строки={rows} файлов={recorded}"
        )
        return {"rows": rows, "objects": recorded}

    async def restore(
        self,
        *,
        user_id: int,
        company_id: int | None,
        specialist_id: int | None,
        deleted_at,
    ) -> dict:
        """Вернуть файлы и снять отметку удаления с сущностей.

        Файлы первыми: карточка без картинки хуже, чем картинка без карточки, а
        между двумя шагами кто-то уже смотрит на витрину.
        """
        pending = await self.repo.pending_deleted_objects(user_id)
        entries = [
            {
                "key": r["object_key"],
                "delete_marker_version_id": r["delete_marker_version_id"],
            }
            for r in pending
        ]
        restored = await s3.restore_keys(entries)
        # Отмечаем весь манифест, а не только успешные: маркер, который не
        # снялся, второй попытки не получит (его VersionId у нас есть, но
        # объект мог уже истечь по lifecycle), и держать строку вечно незачем.
        await self.repo.mark_objects_restored([r["id"] for r in pending])

        rows = await self._restore_rows(company_id, specialist_id, deleted_at)
        lost = len(entries) - restored
        if lost:
            logger.warning(
                f"Аккаунт {user_id}: не вернулось {lost} файлов из {len(entries)} "
                "(версия истекла или бакет без версионирования)"
            )
        logger.info(
            f"Контент аккаунта {user_id} возвращён | строки={rows} файлов={restored}"
        )
        return {"rows": rows, "objects": restored}

    async def forget(self, user_id: int) -> int:
        """Забыть манифест: грейс истёк, возвращать уже нечего."""
        return await self.repo.forget_deleted_objects(user_id)

    # --- Внутреннее --------------------------------------------------------

    async def _soft_delete_rows(
        self, company_id: int | None, specialist_id: int | None, deleted_at
    ) -> dict[str, int]:
        rows: dict[str, int] = {}
        if company_id is not None:
            rows |= await self.repo.soft_delete_company_content(company_id, deleted_at)
        if specialist_id is not None:
            rows |= await self.repo.soft_delete_specialist_content(
                specialist_id, deleted_at
            )
        return rows

    async def _restore_rows(
        self, company_id: int | None, specialist_id: int | None, deleted_at
    ) -> dict[str, int]:
        rows: dict[str, int] = {}
        if company_id is not None:
            rows |= await self.repo.restore_company_content(company_id, deleted_at)
        if specialist_id is not None:
            rows |= await self.repo.restore_specialist_content(specialist_id, deleted_at)
        return rows

    async def _delete_media(
        self, company_id: int | None, specialist_id: int | None
    ) -> list[dict]:
        """Удалить файлы аккаунта, кроме тех, на которые ссылается кто-то ещё."""
        urls: list[str] = []
        if company_id is not None:
            urls += await self.repo.company_media_urls(company_id)
        if specialist_id is not None:
            urls += await self.repo.specialist_media_urls(specialist_id)

        shared = await self.repo.referenced_elsewhere(urls, company_id, specialist_id)
        # Оригинал и превью — один стем и одна судьба: снимок заказа хранит
        # адрес превью, и удаление оригинала «по отдельности» оставило бы
        # покупателю карточку, которую нечем показать в полный размер. То же
        # правило считает сирот в scripts/cleanup_orphan_s3.py.
        kept_stems = {s3.key_stem(s3.key_from_url(u)) for u in shared}
        doomed = [
            key
            for key in dict.fromkeys(s3.key_from_url(u) for u in urls)
            if s3.key_stem(key) not in kept_stems
        ]
        if kept_stems:
            logger.info(
                f"Оставляем в бакете файлы {len(kept_stems)} изображений: "
                "на них ссылается кто-то помимо этого аккаунта"
            )

        entries = await s3.delete_keys(doomed)

        # Ролики — префиксом целиком: имена HLS-сегментов придумывает
        # транскодер, в БД их нет (см. services/video_posts._purge).
        for author_type, author_id in (
            ("company", company_id),
            ("specialist", specialist_id),
        ):
            if author_id is None:
                continue
            for video_id in await self.repo.video_post_ids(author_type, author_id):
                entries += await s3.delete_prefix_entries(f"video-posts/{video_id}/")

        return entries


async def retire_account_content(
    pool: asyncpg.Pool,
    *,
    user_id: int,
    company_id: int | None,
    specialist_id: int | None,
    deleted_at,
) -> None:
    """Фоновая часть удаления аккаунта: выдача → сущности → файлы.

    Порядок не произвольный. Документы Typesense уходят первыми, потому что
    выдача — самая заметная витрина; файлы последними, потому что это
    единственный необратимый шаг (вернуть их можно только версионированием) и
    делать его раньше, чем карточка исчезла, незачем.

    Живёт здесь, а не в `UserService`, чтобы удаление и восстановление лежали
    рядом и читались как одна пара.

    Фиды компании останавливаются раньше всего остального: импорт, пришедший
    посреди удаления, воскресил бы товары и принёс бы обратно фото, которые
    следующий шаг как раз стирает. Сами фиды не удаляются — см.
    `clients/catalog_importer.py`.
    """
    if company_id is not None:
        await catalog_importer.suspend_company_feeds(company_id)
        await ts_sync.delete_company(company_id)
        await ts_sync.delete_all_company_products(pool, company_id)
        await ts_sync.delete_all_author_video_posts("company", company_id)
    if specialist_id is not None:
        await ts_sync.delete_specialist(specialist_id, pool)
        await ts_sync.delete_all_specialist_projects(pool, specialist_id)
        await ts_sync.delete_all_specialist_articles(pool, specialist_id)
        await ts_sync.delete_all_author_video_posts("specialist", specialist_id)

    await AccountContentService(pool).strip(
        user_id=user_id,
        company_id=company_id,
        specialist_id=specialist_id,
        deleted_at=deleted_at,
    )


async def return_account_content(
    pool: asyncpg.Pool,
    *,
    user_id: int,
    company_id: int | None,
    specialist_id: int | None,
    deleted_at,
) -> None:
    """Фоновая часть восстановления: файлы и сущности → выдача.

    Зеркало `retire_account_content`. Ресинк идёт последним осознанно: запросы
    индексации отбрасывают удалённые строки, и ресинк до снятия отметки просто
    не нашёл бы товаров — компания вернулась бы с пустым каталогом до первой
    следующей правки.
    """
    await AccountContentService(pool).restore(
        user_id=user_id,
        company_id=company_id,
        specialist_id=specialist_id,
        deleted_at=deleted_at,
    )

    if company_id is not None:
        await ts_sync.fetch_and_upsert_company(pool, company_id)
        await ts_sync.resync_company_products(pool, company_id)
        await ts_sync.reindex_author_video_posts(pool, "company", company_id)
    if specialist_id is not None:
        await ts_sync.fetch_and_upsert_specialist(pool, specialist_id)
        await ts_sync.resync_specialist_projects(pool, specialist_id)
        await ts_sync.resync_specialist_articles(pool, specialist_id)
        await ts_sync.reindex_author_video_posts(pool, "specialist", specialist_id)

    # Фиды — последними: импорт должен прийти в уже восстановленный каталог.
    # Возвращаются они в то состояние, что было: выключенный компанией фид
    # остаётся выключенным.
    if company_id is not None:
        await catalog_importer.resume_company_feeds(company_id)
