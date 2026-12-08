import asyncio

from fastapi import HTTPException, UploadFile

import app.typesense.sync as ts_sync
from app.clients.s3 import delete_file, upload_image, upload_image_stream
from app.config import settings
from app.exceptions import (
    CompanyExists,
    CompanyForbidden,
    CompanyNotFound,
    CompanyPhoneConflict,
    DatabaseError,
)
from app.models import CompanyAdminUpdate, CompanyCreate, CompanyResponse, CompanyUpdate, UserType
from app.models.activity import ActivityAction, ActivityEntity
from app.repositories.companies import CompanyRepository
from app.repositories.notification_settings import NotificationSettingsRepository
from app.services.activity import record_user_activity
from app.services.file_release import missing_files
from app.utils.activity_diff import build_changes
from app.utils.logging import get_logger
from app.utils.short_code import build_share_url
from app.utils.uploaded_images import check_own_images

logger = get_logger("services.companies")

_ALLOWED_CONTENT_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
_LOGO_BUCKET = "companies/logos"
_MAX_LOGO_SIZE = 10 * 1024 * 1024  # 10 MB
# У сетевой компании точек и номеров может быть много — лимиты шире, чем у контактов (10)
_MAX_PHONES = 30
_MAX_BRANCHES = 50


def _to_response(
    row,
    cities: list[dict] | None = None,
    contacts: list[dict] | None = None,
    branches: list[dict] | None = None,
    phones: list[dict] | None = None,
    services: list[dict] | None = None,
) -> dict:
    """Конвертирует запись компании в dict с абсолютными URL."""
    data = dict(row)
    if cities is not None:
        data["cities"] = cities
    if contacts is not None:
        data["contacts"] = contacts
    if branches is not None:
        data["branches"] = branches
    if phones is not None:
        data["phones"] = phones
    if services is not None:
        data["services"] = services
    data["share_url"] = build_share_url("company", data.get("id"))
    return CompanyResponse.model_validate(data).model_dump()


class CompanyService:
    def __init__(self, repo: CompanyRepository):
        self.repo = repo

    async def _full_response(self, company) -> dict:
        """Собрать полный ответ компании (города, контакты, филиалы, телефоны)."""
        company_id = company["id"]
        cities = await self.repo.get_cities(company_id)
        contacts = await self.repo.get_contacts(company_id)
        branches = await self.repo.get_branches(company_id)
        phones = await self.repo.get_phones(company_id)
        services = await self.repo.get_services(company_id)
        return _to_response(company, cities, contacts, branches, phones, services)

    async def create_company(self, company: CompanyCreate, current_user: dict) -> int:
        if current_user["user_type"] != UserType.COMPANY:
            raise HTTPException(status_code=403, detail="Только пользователи типа 'company' могут создавать компании")

        # После регистрации компания уже существует — активируем и заполняем
        try:
            existing = await self.repo.get_by_user_id(current_user["id"])
        except Exception:
            existing = None

        if existing is not None:
            # Онбординг: обновляем поля профиля.
            # is_published=True выставляем только при первом заполнении (name было
            # пустым). Если компания уже проходила онбординг — публикацию не
            # трогаем, чтобы повторный онбординг не поднимал снятую с публикации
            # компанию. is_active сюда не доезжает вовсе: его нет в CompanyUpdate.
            is_first_onboarding = existing["name"] == ""
            update_data = CompanyUpdate(
                name=company.name,
                is_nationwide=company.is_nationwide,
                is_published=True if is_first_onboarding else None,
            )
            try:
                # is_admin=False — is_published разрешён для не-администраторов
                company_id = await self.repo.update(update_data, existing["id"], current_user["id"], is_admin=False)
                asyncio.create_task(ts_sync.fetch_and_upsert_company(self.repo.pool, company_id))
                return company_id
            except CompanyExists as e:
                raise HTTPException(status_code=409, detail=str(e))
            except DatabaseError as e:
                raise HTTPException(status_code=500, detail=str(e))
        else:
            # Не должно случаться после миграции, но на всякий случай
            raise HTTPException(status_code=500, detail="Профиль компании не найден. Обратитесь к администратору.")

    async def get_company_admin(self, company_id: int) -> dict:
        """Полный профиль компании для администратора (без ограничений видимости)."""
        company = await self.repo.get_by_id(company_id, is_admin=True)
        if not company:
            raise HTTPException(status_code=404, detail="Компания не найдена")
        return await self._full_response(company)

    async def get_all_companies(self, page: int, size: int, current_user: dict | None) -> dict:
        user_id = current_user['id'] if current_user else None
        is_admin = current_user['user_type'] == UserType.ADMIN if current_user else False

        limit = size
        offset = (page - 1) * size
        if page < 1:
            raise HTTPException(status_code=400, detail="Неверный номер страницы")

        all_companies = await self.repo.get_all(user_id, is_admin, limit, offset)
        companies_list = [_to_response(company) for company in all_companies]

        return {
            "companies": companies_list,
            "pagination": {"page": page, "size": size, "count": len(companies_list)},
        }

    async def get_company_by_id(self, company_id: int, current_user: dict | None) -> dict:
        user_id = current_user['id'] if current_user else None
        is_admin = current_user['user_type'] == UserType.ADMIN if current_user else False

        company = await self.repo.get_by_id(company_id, user_id, is_admin)
        if not company:
            raise HTTPException(status_code=404, detail="Компания не найдена")
        return await self._full_response(company)

    async def get_company_by_user_id(self, user_id: int) -> dict:
        try:
            company = await self.repo.get_by_user_id(user_id)
        except CompanyNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))
        return await self._full_response(company)

    async def get_company_id_by_user_id(self, user_id: int) -> int:
        try:
            return await self.repo.get_id_by_user_id(user_id)
        except CompanyNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))

    async def update_company(self, company_id: int, company_update: CompanyUpdate, current_user: dict) -> dict:
        user_id = current_user['id']
        is_admin = current_user['user_type'] == UserType.ADMIN

        # Флаги доверия отдаёт только админская схема. Не-администратору,
        # приславшему их, отвечаем 403 до слоя БД: обнуление через model_copy
        # ставило поле в fields_set, и exclude_unset увозил его в UPDATE как
        # NULL — отказ приходил от NOT NULL в базе, то есть случайно.
        admin_only = {"is_verified", "is_active"} & company_update.model_fields_set
        if admin_only and not is_admin:
            raise HTTPException(
                status_code=403,
                detail="Изменять верификацию и активность компании может только администратор",
            )

        # Состояние до правки — для журнала. Читается теми же аргументами, что и
        # чтение «после» ниже, поэтому прав не расширяет: чужая компания вернёт
        # None, а отказ по-прежнему придёт из repo.update.
        before = await self.repo.get_by_id(company_id, user_id, is_admin)

        # Первое заполнение названия публикует компанию — то же правило, что в
        # create_company. Регистрация заводит пустую карточку с
        # is_published=false, GET /companies/me её отдаёт, и мастер настройки
        # называет компанию через PATCH, а не POST: без этой ветки каждая новая
        # компания оставалась скрытой. Явно присланный is_published не трогаем.
        if (
            before is not None
            and before.get("name") == ""
            and (company_update.name or "").strip()
            and "is_published" not in company_update.model_fields_set
        ):
            company_update = company_update.model_copy(update={"is_published": True})

        # Извлекаем city_ids до передачи в repo.update (он не знает про это поле)
        city_ids = company_update.city_ids
        if city_ids is not None:
            company_update = company_update.model_copy(update={"city_ids": None})

        # Проверяем, меняются ли поля, влияющие на документы всех продуктов компании:
        # name/is_verified/is_published/is_active — на company_name/is_public;
        # is_nationwide и города (city_ids, ниже) — на фильтрацию выдачи по городу.
        # Подпись автора в роликах компании денормализована в документ
        # video_posts, поэтому смена названия или логотипа требует своего
        # ресинка — набор полей и коллекция другие, чем у товаров.
        needs_author_resync = (
            company_update.name is not None or
            company_update.logo is not None or
            company_update.logo_thumbnail is not None
        )

        needs_product_resync = (
            company_update.name is not None or
            getattr(company_update, "is_verified", None) is not None or
            company_update.is_published is not None or
            getattr(company_update, "is_active", None) is not None or
            company_update.is_nationwide is not None or
            city_ids is not None
        )

        try:
            await self.repo.update(
                company_update, company_id, user_id, is_admin, exclude={"order_email_notifications"}
            )
        except CompanyForbidden as e:
            raise HTTPException(status_code=403, detail=str(e))
        except CompanyExists as e:
            raise HTTPException(status_code=409, detail=str(e))
        except DatabaseError as e:
            raise HTTPException(status_code=500, detail=str(e))

        # Письмо о новых заказах живёт в матрице уведомлений владельца, а не в
        # колонке компании. Запись после repo.update: права на компанию он уже проверил.
        if "order_email_notifications" in company_update.model_fields_set and before is not None:
            value = company_update.order_email_notifications
            if value is not None:
                await NotificationSettingsRepository(self.repo.pool).set_cell(
                    before["user_id"], "new_order", "email", value
                )

        # Обновляем города если переданы
        if city_ids is not None:
            await self.repo.set_cities(company_id, city_ids)

        # Синхронизируем компанию в Typesense (fire-and-forget)
        asyncio.create_task(ts_sync.fetch_and_upsert_company(self.repo.pool, company_id))

        # Если изменилась верификация, публикация или активность компании —
        # переиндексируем все её продукты, т.к. is_public зависит от этих полей
        if needs_product_resync:
            asyncio.create_task(ts_sync.resync_company_products(self.repo.pool, company_id))

        if needs_author_resync:
            ts_sync.schedule(
                ts_sync.resync_author_video_posts(self.repo.pool, "company", company_id),
                name=f"resync_author_video_posts:company:{company_id}",
            )

        # Возвращаем обновлённую компанию
        company = await self.repo.get_by_id(company_id, user_id, is_admin)
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.COMPANY,
            entity_id=company_id,
            company_id=company_id,
            metadata=build_changes(
                company_update.model_dump(exclude_unset=True),
                entity=ActivityEntity.COMPANY,
                before=dict(before) if before else None,
                extra={"city_ids": city_ids} if city_ids is not None else None,
            ),
        )
        return await self._full_response(company)

    async def _release_logo(self, url: str | None) -> None:
        """Стереть прежний логотип из бакета, если он больше ни у кого не стоит.

        Логотип — чужое изображение: убранное или заменённое человеком не должно
        оставаться в открытом бакете. Но ключ адресуется содержимым, и тот же
        файл может стоять у другой компании, поэтому сначала проверка. Зовётся
        только ПОСЛЕ записи новой ссылки: раньше файл стирался до загрузки
        нового, и её отказ оставлял компанию со ссылкой на удалённый файл.

        Не смогли проверить или удалить — файл остаётся (его подберёт
        scripts/cleanup_orphan_s3.py): лишний объект дешевле битой карточки.
        Превью лежит рядом с оригиналом и уходит вместе с ним — см. delete_file.
        """
        if not url:
            return
        try:
            if await self.repo.logo_in_use(url):
                return
            await delete_file(url)
        except Exception as e:
            logger.warning(f"release_logo | файл оставлен url={url} err={e}")

    async def _editable_company(self, company_id: int, current_user: dict):
        """Карточка, которую этот пользователь вправе менять: своя или любая для админа."""
        user_id = current_user['id'] if current_user else None
        is_admin = current_user['user_type'] == UserType.ADMIN if current_user else False

        company = await self.repo.get_by_id(company_id, user_id, is_admin)
        if company is None:
            raise HTTPException(status_code=404, detail="Компания не найдена")
        if company['user_id'] != current_user['id'] and current_user['user_type'] != UserType.ADMIN:
            raise HTTPException(status_code=403, detail="Нет прав на редактирование этой компании")
        return company

    async def upload_logo_file(self, company_id: int, file: UploadFile, current_user: dict) -> dict:
        """Положить логотип в бакет, НЕ ставя его компании.

        Форма профиля грузит файл сразу, как его выбрали, а ставит при
        сохранении (`attach_logo`): «Отмена» не должна оставлять новый логотип
        на сайте. В БД здесь не пишется ничего — брошенный файл подбирает
        scripts/cleanup_orphan_s3.py, повторная загрузка тех же байтов ничего
        не дублирует (ключ адресуется содержимым).
        """
        await self._editable_company(company_id, current_user)

        content_type = file.content_type or "image/png"
        if content_type not in _ALLOWED_CONTENT_TYPES:
            raise HTTPException(status_code=400, detail=f"Недопустимый тип файла: {content_type}")

        ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename and "." in file.filename else "png"
        result = await upload_image_stream(
            file=file,
            filename=f"company_{company_id}_logo.{ext}",
            bucket=_LOGO_BUCKET,
            content_type=content_type,
            max_size=_MAX_LOGO_SIZE,
            generate_thumbnail=True,
        )
        logo_url = result["public_url"]
        return {"logo_url": logo_url, "logo_thumbnail": result["variants"].get("thumbnail", logo_url)}

    async def attach_logo(
        self, company_id: int, logo_url: str, logo_thumbnail: str, current_user: dict
    ) -> dict:
        """Поставить компании логотип, загруженный заранее (`upload_logo_file`).

        Адреса пишет клиент, поэтому проверяются: только наша папка логотипов,
        превью от того же оригинала, и файл ещё лежит в бакете — между загрузкой
        и сохранением его могло освободить чужое удаление того же логотипа.
        """
        company = await self._editable_company(company_id, current_user)
        check_own_images([{"url": logo_url, "thumbnail_url": logo_thumbnail}], _LOGO_BUCKET)
        if await missing_files([logo_url, logo_thumbnail]):
            raise HTTPException(status_code=422, detail="Логотип нужно загрузить заново: файл не найден")
        return await self._store_logo(company, logo_url, logo_thumbnail, current_user)

    async def _store_logo(self, company, logo_url: str, thumb_url: str, current_user: dict) -> dict:
        """Записать новый логотип и сделать всё, что за этим следует.

        Прежний файл освобождается только после записи новой ссылки; карточка
        компании и подпись автора в её роликах переиндексируются; в журнал —
        одно событие. Общее для старой ручки (файл в запросе) и привязки.
        """
        company_id = company["id"]
        is_admin = current_user['user_type'] == UserType.ADMIN
        update_data = CompanyUpdate(
            logo=logo_url,
            logo_thumbnail=thumb_url,
        )
        await self.repo.update(update_data, company_id, current_user['id'], is_admin)
        await self._release_logo(company.get("logo"))
        asyncio.create_task(ts_sync.fetch_and_upsert_company(self.repo.pool, company_id))
        # Логотип — аватар автора в карточке видео, он лежит в документе.
        ts_sync.schedule(
            ts_sync.resync_author_video_posts(self.repo.pool, "company", company_id),
            name=f"resync_author_video_posts:company:{company_id}",
        )

        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.IMAGE_ADDED,
            entity_type=ActivityEntity.COMPANY,
            entity_id=company_id,
            company_id=company_id,
            metadata={"logo": True},
        )
        return {"logo_url": logo_url, "logo_thumbnail": thumb_url}

    async def upload_logo(
        self,
        company_id: int,
        file: UploadFile,
        current_user: dict,
    ) -> dict:
        """Загрузить логотип и сразу поставить его (старая ручка: мобильное
        приложение и вкладки, открытые до перехода на загрузку при выборе)."""
        company = await self._editable_company(company_id, current_user)

        content_type = file.content_type or "image/png"
        if content_type not in _ALLOWED_CONTENT_TYPES:
            raise HTTPException(status_code=400, detail=f"Недопустимый тип файла: {content_type}")

        file_bytes = await file.read()
        if len(file_bytes) > _MAX_LOGO_SIZE:
            raise HTTPException(status_code=400, detail="Размер файла превышает 10 МБ")

        ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename and "." in file.filename else "png"
        upload_filename = f"company_{company_id}_logo.{ext}"

        result = await upload_image(
            file_bytes=file_bytes,
            filename=upload_filename,
            bucket=_LOGO_BUCKET,
            content_type=content_type,
            generate_thumbnail=True,
        )

        logo_url = result["public_url"]
        thumb_url = result["variants"].get("thumbnail", logo_url)
        return await self._store_logo(company, logo_url, thumb_url, current_user)

    async def delete_logo(self, company_id: int, current_user: dict):
        user_id = current_user['id'] if current_user else None
        is_admin = current_user['user_type'] == UserType.ADMIN if current_user else False

        company = await self.repo.get_by_id(company_id, user_id, is_admin)
        if company is None:
            raise HTTPException(status_code=404, detail="Компания не найдена")
        if company['user_id'] != current_user['id'] and current_user['user_type'] != UserType.ADMIN:
            raise HTTPException(status_code=403, detail="Нет прав на редактирование этой компании")

        update_data = CompanyUpdate(logo=None, logo_thumbnail=None, is_published=False)
        await self.repo.update(update_data, company_id, current_user['id'], is_admin)
        await self._release_logo(company.get("logo"))
        # Удаление логотипа снимает компанию с публикации — в журнале это видно
        # по метаданным, иначе «исчезла с витрины» пришлось бы объяснять заново.
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.IMAGE_REMOVED,
            entity_type=ActivityEntity.COMPANY,
            entity_id=company_id,
            company_id=company_id,
            metadata={"logo": True, "changes": {"is_published": [True, False]}},
        )
        asyncio.create_task(ts_sync.fetch_and_upsert_company(self.repo.pool, company_id))
        ts_sync.schedule(
            ts_sync.resync_author_video_posts(self.repo.pool, "company", company_id),
            name=f"resync_author_video_posts:company:{company_id}",
        )

    async def set_priority(self, ids: list[int]) -> None:
        """
        Задать кураторский порядок выдачи для компаний.

        Порядок id в списке = порядок выдачи. Все ранее ранжированные компании,
        не попавшие в список, теряют приоритет (priority_rank -> NULL).
        """
        affected = await self.repo.set_priority_ranks(ids)
        logger.info(f"set_priority | ids={ids} affected={len(affected)}")
        # Одно событие на всю расстановку, а не на компанию: это один
        # кураторский жест, и в ленте он должен читаться одной строкой.
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.REORDERED,
            entity_type=ActivityEntity.COMPANY,
            metadata={"ids": ids[:50], "count": len(ids), "affected": len(affected)},
        )
        for company_id, priority_rank in affected:
            asyncio.create_task(ts_sync.fetch_and_upsert_company(self.repo.pool, company_id))
            ts_sync.schedule(
                ts_sync.update_company_priority_rank(self.repo.pool, company_id, priority_rank),
                name=f"update_company_priority_rank:{company_id}",
            )

    async def get_feed_featured(self, company_id: int) -> list[int]:
        return await self.repo.get_feed_featured(company_id)

    async def set_feed_featured(self, company_id: int, product_ids: list[int]) -> list[int]:
        """Заменить товары, которые компания выбрала для ленты каталога.

        Лента увидит выбор при следующем обновлении каталога в памяти
        (FEED_PRODUCTS_CATALOG_TTL_SECONDS), уже открытые ленты — нет.
        """
        ids = list(dict.fromkeys(product_ids))
        limit = settings.FEED_FEATURED_MAX_PER_COMPANY
        if len(ids) > limit:
            raise HTTPException(status_code=422, detail=f"Можно выбрать не больше {limit} товаров")
        foreign = await self.repo.foreign_product_ids(company_id, ids) if ids else []
        if foreign:
            raise HTTPException(status_code=422, detail=f"Товары не принадлежат компании: {foreign}")
        saved = await self.repo.set_feed_featured(company_id, ids)
        logger.info(f"set_feed_featured | company={company_id} ids={saved}")
        return saved

    async def set_verified(self, company_id: int, is_verified: bool) -> dict:
        """Установить статус верификации компании (только для админа)."""
        update_data = CompanyAdminUpdate(is_verified=is_verified)
        try:
            await self.repo.update(update_data, company_id, user_id=0, is_admin=True)
        except CompanyForbidden as e:
            raise HTTPException(status_code=404, detail=str(e))
        except DatabaseError as e:
            raise HTTPException(status_code=500, detail=str(e))

        asyncio.create_task(ts_sync.fetch_and_upsert_company(self.repo.pool, company_id))
        ts_sync.schedule(ts_sync.resync_company_products(self.repo.pool, company_id))

        company = await self.repo.get_by_id(company_id, is_admin=True)
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.VERIFIED if is_verified else ActivityAction.UNVERIFIED,
            entity_type=ActivityEntity.COMPANY,
            entity_id=company_id,
            company_id=company_id,
        )
        return await self._full_response(company)

    async def delete_company(self, company_id: int, current_user: dict):
        user_id = current_user['id']
        if current_user['user_type'] == UserType.ADMIN:
            user_id = None

        try:
            await self.repo.delete(company_id, user_id)
        except CompanyForbidden as e:
            raise HTTPException(status_code=403, detail=str(e))
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.COMPANY,
            entity_id=company_id,
            company_id=company_id,
        )
        asyncio.create_task(ts_sync.delete_company(company_id))

    async def restore_company(self, company_id: int, current_user: dict):
        user_id = current_user['id']
        if current_user['user_type'] == UserType.ADMIN:
            user_id = None

        if user_id:
            company = await self.repo.get_by_id(company_id, user_id=user_id)
            if not company:
                raise HTTPException(status_code=404, detail="Компания не найдена")

        res = await self.repo.restore(company_id)
        if not res:
            raise HTTPException(status_code=404, detail="Компания не найдена")
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.RESTORED,
            entity_type=ActivityEntity.COMPANY,
            entity_id=company_id,
            company_id=company_id,
        )
        asyncio.create_task(ts_sync.fetch_and_upsert_company(self.repo.pool, company_id))

    # --- Contacts ---

    async def replace_contacts(self, company_id: int, contacts: list[dict]) -> list[dict]:
        """Полностью заменить контакты компании."""
        if len(contacts) > 10:
            raise HTTPException(status_code=400, detail="Нельзя добавить более 10 контактов")
        result = await self.repo.replace_contacts(company_id, contacts)
        # Контакты заменяются целиком, поэтому событие одно и про набор, а не про
        # отдельный контакт: какой именно из десяти поменяли, PUT не сообщает.
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.COMPANY_CONTACT,
            company_id=company_id,
            metadata={"count": len(result)},
        )
        return result

    async def delete_contact(self, company_id: int, contact_id: int):
        """Удалить контакт компании."""
        deleted = await self.repo.delete_contact(contact_id, company_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Контакт не найден")
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.COMPANY_CONTACT,
            entity_id=contact_id,
            company_id=company_id,
        )

    # --- Branches (точки/филиалы) ---

    async def create_branch(self, company_id: int, branch: dict) -> dict:
        """Создать филиал компании.

        Город филиала не спрашивается у пользователя — репозиторий выводит его
        из координат адреса (ближайший город, в радиус охвата которого попала
        точка). Точка вне всех городов — трасса, СНТ — остаётся без города.
        """
        if await self.repo.count_branches(company_id) >= _MAX_BRANCHES:
            raise HTTPException(
                status_code=400, detail=f"Нельзя добавить более {_MAX_BRANCHES} филиалов"
            )
        try:
            created = await self.repo.create_branch(company_id, branch)
        except CompanyNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))
        asyncio.create_task(ts_sync.fetch_and_upsert_company(self.repo.pool, company_id))
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.CREATED,
            entity_type=ActivityEntity.COMPANY_BRANCH,
            entity_id=created["id"],
            company_id=company_id,
            metadata={"city_id": created.get("city_id")},
        )
        return created

    async def update_branch(self, company_id: int, branch_id: int, branch: dict) -> dict:
        """Обновить филиал компании. Смена адреса пересчитывает город."""
        updated = await self.repo.update_branch(company_id, branch_id, branch)
        if updated is None:
            raise HTTPException(status_code=404, detail="Филиал не найден")
        asyncio.create_task(ts_sync.fetch_and_upsert_company(self.repo.pool, company_id))
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.COMPANY_BRANCH,
            entity_id=branch_id,
            company_id=company_id,
            metadata={"fields": sorted(branch)},
        )
        return updated

    async def delete_branch(self, company_id: int, branch_id: int):
        """Удалить филиал компании (телефоны уходят каскадом)."""
        deleted = await self.repo.delete_branch(company_id, branch_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Филиал не найден")
        asyncio.create_task(ts_sync.fetch_and_upsert_company(self.repo.pool, company_id))
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.COMPANY_BRANCH,
            entity_id=branch_id,
            company_id=company_id,
            metadata={"phones_cascaded": True},
        )

    async def get_branches_nearby(
        self,
        company_id: int,
        lat: float | None,
        lon: float | None,
        radius_m: float,
        limit: int,
        city_id: int | None = None,
    ) -> list[dict]:
        """Точки компании относительно координат пользователя или центра города.

        Публичная выдача: компания должна быть видима публично (иначе 404),
        как и в детальном эндпоинте компании.

        Три режима — один и тот же гео-запрос с разной точкой отсчёта: координаты
        пользователя, центр города или ничего (тогда все филиалы без расстояния).
        Радиус в обоих гео-режимах задаёт клиент. Город, у которого не заполнены
        координаты, ведёт себя как «ничего».
        """
        if await self.repo.get_by_id(company_id) is None:
            raise HTTPException(status_code=404, detail="Компания не найдена")

        if lat is None or lon is None:
            if city_id is None:
                return await self.repo.get_branches(company_id)
            origin = await self.repo.get_city_origin(city_id)
            if origin is None:
                raise HTTPException(status_code=400, detail="Город не найден")
            if origin["lat"] is None or origin["lon"] is None:
                logger.warning(f"City has no center | city_id={city_id}")
                return await self.repo.get_branches(company_id)
            lat, lon = origin["lat"], origin["lon"]

        return await self.repo.get_branches_nearby(company_id, lat, lon, radius_m, limit)

    # --- Phones ---

    async def replace_phones(self, company_id: int, phones: list[dict]) -> list[dict]:
        """Полностью заменить телефоны компании с валидацией уровней привязки."""
        if len(phones) > _MAX_PHONES:
            raise HTTPException(
                status_code=400, detail=f"Нельзя добавить более {_MAX_PHONES} телефонов"
            )

        branch_ids = await self.repo.get_company_branch_ids(company_id)
        city_ids = await self.repo.get_company_city_ids(company_id)
        cities_with_branches = await self.repo.get_cities_with_branches(company_id)

        for phone in phones:
            branch_id = phone.get("branch_id")
            city_id = phone.get("city_id")

            if branch_id is not None and city_id is not None:
                raise HTTPException(
                    status_code=400,
                    detail="Телефон нельзя привязать одновременно к филиалу и городу",
                )
            if branch_id is not None and branch_id not in branch_ids:
                raise HTTPException(status_code=400, detail="Филиал не принадлежит компании")
            if city_id is not None:
                if city_id not in city_ids:
                    raise HTTPException(
                        status_code=400, detail="Город не входит в города компании"
                    )
                if city_id in cities_with_branches:
                    raise HTTPException(
                        status_code=400,
                        detail="В городе есть филиалы — привяжите номер к филиалу",
                    )

        try:
            result = await self.repo.replace_phones(company_id, phones)
        except CompanyPhoneConflict as e:
            # Гонка с изменением филиалов/городов — инвариант перепроверен в транзакции
            raise HTTPException(status_code=400, detail=str(e))

        # Телефоны, как и контакты, заменяются целиком — событие про набор.
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.COMPANY,
            entity_id=company_id,
            company_id=company_id,
            metadata={"phones": len(result)},
        )
        return result
