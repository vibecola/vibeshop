"""Окончательное удаление аккаунтов кабинета с истёкшим грейс-периодом.

Удаление аккаунта (`DELETE /api/users/me`) — мягкое: `mydb.users.deleted_at`
снимает компанию или специалиста с витрины, но тридцать дней аккаунт ещё можно
вернуть кнопкой на экране «Аккаунт отключён». По истечении срока аккаунта не
должно оставаться: войти в него нельзя, логин и почта свободны, профиль снят с
публикации окончательно.

Раньше этим занимался один `DELETE FROM mydb.users` в фоновом цикле, и для
компаний он не срабатывал никогда: на `mydb.users` висит
`companies_user_id_fkey ON DELETE RESTRICT`, поэтому удаление падало
`ForeignKeyViolationError`, а общий `try` вокруг всего прохода обрывал и
удаление остальных. Аккаунт продолжал пускать владельца внутрь — ровно тот
баг, из-за которого «Аккаунт отключён» показывался и через полгода.

Теперь у прохода две развязки:

* строку **удаляем физически**, если на неё никто не ссылается (обычный случай
  специалиста: `specialists.user_id` — `ON DELETE SET NULL`);
* строку **обезличиваем**, если ссылки есть (компания с товарами и заказами:
  на `mydb.companies` висит `ON DELETE RESTRICT` из `orders`, и снести продавца
  вместе с историей заказов покупателя нельзя).

В обоих случаях вход становится невозможен: сессии отозваны, пароль затёрт
непроверяемым значением, логин заменён тумбстоуном, почта снята. Сам профиль
(компания/специалист) гасится до удаления пользователя — и потому, что после
`SET NULL` связь с ним уже не найти, и потому, что осиротевший специалист с
`user_id IS NULL` считается живым в `_SPECIALIST_RECONCILE_QUERY` и вернулся бы
в поиск следующим проходом сверки.

Порядок внутри одного аккаунта: сначала Typesense, потом БД. Наоборот — значит
на время между шагами оставить в выдаче товары компании, которой в базе уже
нет; а упавший Typesense не должен мешать удалению самого аккаунта, поэтому все
его ошибки остаются внутри `app.typesense.sync` (там каждый вызов со своим
`try`).
"""
import asyncpg

from app.clients import catalog_importer
from app.config import settings
from app.repositories.sessions import SessionRepository
from app.repositories.users import UserRepository
from app.services.account_content import AccountContentService
from app.typesense import sync as ts_sync
from app.utils import security
from app.utils.logging import get_logger

logger = get_logger("services.account_purge")

# Значение, которое кладётся в password_hash обезличенного аккаунта. Это не
# хеш: argon2 разбирает его как InvalidHash, а `verify_password` превращает
# такую ошибку в «пароль не подошёл». Любой пароль к такому аккаунту не
# подходит — включая пустой.
UNUSABLE_PASSWORD_HASH = "!purged"


class AccountPurgeService:
    """Фоновая зачистка аккаунтов, чей 30-дневный грейс истёк."""

    def __init__(self, pool: asyncpg.Pool, redis=None) -> None:
        self.pool = pool
        self.redis = redis
        self.user_repo = UserRepository(pool)
        self.session_repo = SessionRepository(pool)

    async def purge_expired(self, grace_days: int | None = None) -> dict[str, int]:
        """Зачищает все аккаунты с истёкшим грейсом. Возвращает счётчики.

        Каждый аккаунт обрабатывается под собственным `try`: один сбой (упавший
        Typesense, неожиданный FK) не должен оставлять остальных в живых — это
        и было главной ошибкой прежнего цикла.
        """
        grace_days = grace_days if grace_days is not None else settings.ACCOUNT_DELETE_GRACE_DAYS
        rows = await self.user_repo.list_expired_deleted(grace_days)
        stats = {"deleted": 0, "anonymized": 0, "failed": 0}
        for row in rows:
            try:
                outcome = await self.purge_account(
                    user_id=row["id"],
                    company_id=row["company_id"],
                    specialist_id=row["specialist_id"],
                )
                stats[outcome] += 1
            except Exception as e:
                stats["failed"] += 1
                logger.warning(
                    f"⚠️ Не удалось удалить аккаунт {row['id']} с истёкшим грейсом: {e}"
                )
        return stats

    async def purge_account(
        self,
        user_id: int,
        company_id: int | None,
        specialist_id: int | None,
    ) -> str:
        """Зачищает один аккаунт. Возвращает 'deleted' либо 'anonymized'."""
        await self._purge_search_documents(company_id, specialist_id)
        await self._purge_content(user_id, company_id, specialist_id)
        await self._revoke_sessions(user_id)
        outcome = await self.user_repo.purge_account(
            user_id, company_id, specialist_id, UNUSABLE_PASSWORD_HASH
        )
        if outcome == "deleted":
            logger.info(f"🗑️ Аккаунт {user_id} удалён полностью (грейс истёк)")
        else:
            logger.info(
                f"🕵️ Аккаунт {user_id} обезличен "
                "(грейс истёк, строку держат внешние ссылки)"
            )
        return outcome

    async def _purge_search_documents(
        self, company_id: int | None, specialist_id: int | None
    ) -> None:
        """Снимает всё содержимое аккаунта с публичной выдачи.

        Повтор того, что уже сделал `delete_me`, — намеренный: между мягким
        удалением и зачисткой прошло тридцать дней, за которые документ мог
        вернуться (упавший в тот момент Typesense, ручной реиндекс со старым
        кодом). Все вызовы идемпотентны.
        """
        if company_id is not None:
            await ts_sync.delete_company(company_id)
            await ts_sync.delete_all_company_products(self.pool, company_id)
            await ts_sync.delete_all_author_video_posts("company", company_id)
        if specialist_id is not None:
            await ts_sync.delete_specialist(specialist_id, self.pool)
            await ts_sync.delete_all_specialist_projects(self.pool, specialist_id)
            await ts_sync.delete_all_specialist_articles(self.pool, specialist_id)
            await ts_sync.delete_all_author_video_posts("specialist", specialist_id)

    async def _purge_content(
        self, user_id: int, company_id: int | None, specialist_id: int | None
    ) -> None:
        """Догасить контент и забыть манифест возврата.

        Повтор `strip` — не перестраховка: в момент мягкого удаления S3 мог быть
        недоступен, а фоновую задачу мог оборвать деплой (на остановке им даётся
        десять секунд) — и тогда фотографии товаров провисели бы в публичном
        бакете весь грейс и остались там навсегда. Здесь последняя возможность
        их снять, и она же последняя, где ещё видно, что снимать.

        Манифест после этого удаляется: грейс истёк, восстановления не будет, а
        сами версии объектов доживают свой срок по правилу жизненного цикла
        бакета.
        """
        deleted_at = await self.user_repo.get_deleted_at(user_id)
        # Восстановления уже не будет — фиды компании сносятся: в строке фида
        # лежит адрес выгрузки поставщика, иногда с ключом доступа в ссылке.
        # Остановка перед этим повторяется по той же причине, что и `strip`
        # ниже: в момент удаления импортёр мог быть недоступен, а импортёр
        # прошлой сборки удалять ещё не умеет. Строка компании после очистки
        # остаётся, и без отметки её фиды ходили бы бессрочно.
        if company_id is not None:
            await catalog_importer.suspend_company_feeds(company_id)
            await catalog_importer.purge_company_feeds(company_id)
        service = AccountContentService(self.pool)
        await service.strip(
            user_id=user_id,
            company_id=company_id,
            specialist_id=specialist_id,
            deleted_at=deleted_at,
        )
        await service.forget(user_id)

    async def _revoke_sessions(self, user_id: int) -> None:
        """Отзывает refresh-сессии в БД и выметает access-токены из Redis.

        Физическое удаление строки унесло бы `mydb.sessions` каскадом, но
        access-токен живёт в Redis до часа и о своей строке в БД не знает —
        без этого шага обезличенный аккаунт ещё час отвечал бы живыми
        страницами.
        """
        family_ids = await self.session_repo.revoke_all_for_user(user_id)
        if not self.redis:
            return
        for family_id in family_ids:
            index_key = security.session_family_key(family_id)
            tokens = await self.redis.zmembers(index_key)
            if tokens:
                await self.redis.delete(*(security.session_key(t) for t in tokens))
            await self.redis.delete(index_key)
