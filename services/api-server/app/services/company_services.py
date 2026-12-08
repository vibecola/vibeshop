"""Услуги компании — бизнес-логика вокруг одной услуги.

Права проверяет роутер (своя компания по сессии или админ); здесь — лимит,
уникальность названия, проверка адресов фото, журнал и ресинк документа
компании в Typesense: названия, описания и «что входит» лежат в
`services_text`, по ним компания находится в поиске.

Файл убранного фото или удалённой услуги уходит из бакета, только если он
больше ничей: ключи адресуются содержимым, и одно фото может стоять в двух
услугах (services/file_release.py). Файлы удалённого аккаунта —
services/account_content.py.
"""

import asyncio

import asyncpg
from fastapi import HTTPException, UploadFile

import app.typesense.sync as ts_sync
from app.clients.s3 import upload_image_stream
from app.models import UserType
from app.models.activity import ActivityAction, ActivityEntity
from app.models.company_services import MAX_SERVICES, CompanyServiceIn
from app.repositories.company_services import (
    CompanyServicesRepository,
    ServiceLimitReached,
    ServiceNameTaken,
)
from app.services.activity import record_user_activity
from app.services.file_release import missing_files, schedule_release
from app.utils.uploaded_images import check_own_images

# Папка бакета с фото услуг. В теле сохранения принимаются только адреса
# отсюда — см. _check_images.
IMAGES_BUCKET = "company-services"
_MAX_IMAGE_SIZE = 20 * 1024 * 1024
_ALLOWED_CONTENT_TYPES = {
    "image/jpeg", "image/png", "image/webp", "image/heic", "image/heif",
}

# Ссылки на задачи ресинка: asyncio держит задачи только слабо.
_background_tasks: set[asyncio.Task] = set()


def _resync_company(pool, company_id: int) -> None:
    task = asyncio.create_task(ts_sync.fetch_and_upsert_company(pool, company_id))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def _image_urls(images: list[dict] | None) -> list[str]:
    return [url for image in images or [] for url in (image.get("url"), image.get("thumbnail_url")) if url]


async def _check_uploaded(images: list[dict], known: list[dict] | None = None) -> None:
    """Новые фото услуги должны лежать в бакете: между загрузкой и сохранением
    файл мог быть освобождён чужим удалением того же фото."""
    already = {image.get("url") for image in known or []}
    fresh = [image["url"] for image in images if image["url"] not in already]
    if await missing_files(fresh):
        raise HTTPException(status_code=422, detail="Фото нужно загрузить заново: файл не найден")


def _check_images(images: list[dict]) -> None:
    """Только свои адреса из company-services/ — общее правило в `utils/uploaded_images`."""
    check_own_images(images, IMAGES_BUCKET, url_key="url")


class CompanyServicesService:
    def __init__(self, repo: CompanyServicesRepository):
        self.repo = repo

    async def _check_cities(self, city_ids: list[int] | None) -> None:
        if not city_ids:
            return
        known = await self.repo.existing_city_ids(city_ids)
        if len(known) != len(city_ids):
            raise HTTPException(status_code=422, detail="Одного из городов нет в справочнике")

    async def get_services(self, company_id: int) -> list[dict]:
        return await self.repo.get_for_company(company_id)

    async def get_service(self, company_id: int, service_id: int) -> dict:
        row = await self.repo.get_one(company_id, service_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Услуга не найдена")
        return row

    async def get_visible_service(self, service_id: int, current_user: dict | None) -> dict:
        """Одна услуга для приложения и ссылки. Чужой черновик или услуга
        скрытой компании — 404, как несуществующая: 403 подтвердил бы, что
        номер занят."""
        user_id = current_user["id"] if current_user else None
        is_admin = bool(current_user) and current_user["user_type"] == UserType.ADMIN
        row = await self.repo.get_visible(service_id, user_id, is_admin)
        if row is None:
            raise HTTPException(status_code=404, detail="Услуга не найдена")
        service = {k: v for k, v in row.items() if not k.startswith("company_")}
        service["company_id"] = row["company_id"]
        service["company"] = {
            "id": row["company_id"],
            "name": row["company_name"],
            "logo_thumbnail": row["company_logo_thumbnail"],
        }
        return service

    async def create_service(self, company_id: int, data: CompanyServiceIn) -> dict:
        payload = data.model_dump(mode="json")
        _check_images(payload["images"])
        await self._check_cities(payload["city_ids"])
        await _check_uploaded(payload["images"])
        try:
            row = await self.repo.create(company_id, payload, MAX_SERVICES)
        except ServiceLimitReached:
            raise HTTPException(
                status_code=400, detail=f"Нельзя добавить более {MAX_SERVICES} услуг"
            )
        except ServiceNameTaken:
            raise HTTPException(status_code=422, detail=f"Услуга «{data.name}» уже есть")
        except asyncpg.ForeignKeyViolationError:
            # Админская ручка с номером несуществующей компании.
            raise HTTPException(status_code=404, detail="Компания не найдена")
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.CREATED,
            entity_type=ActivityEntity.COMPANY_SERVICE,
            entity_id=row["id"],
            company_id=company_id,
            metadata={"name": row["name"], "is_published": row["is_published"]},
        )
        _resync_company(self.repo.pool, company_id)
        return row

    async def update_service(
        self, company_id: int, service_id: int, data: CompanyServiceIn
    ) -> dict:
        payload = data.model_dump(mode="json")
        _check_images(payload["images"])
        await self._check_cities(payload["city_ids"])
        before = await self.repo.get_one(company_id, service_id)
        if before is None:
            raise HTTPException(status_code=404, detail="Услуга не найдена")
        await _check_uploaded(payload["images"], before.get("images"))
        try:
            row = await self.repo.update(company_id, service_id, payload)
        except ServiceNameTaken:
            raise HTTPException(status_code=422, detail=f"Услуга «{data.name}» уже есть")
        if row is None:
            raise HTTPException(status_code=404, detail="Услуга не найдена")
        # Убранные из услуги фото: оставшиеся держит сама строка, так что на
        # освобождение можно отдать весь прежний набор.
        schedule_release(self.repo.pool, *_image_urls(before.get("images")))
        # Публикация и снятие — отдельные действия журнала, как у товара:
        # «сняли с витрины» — не то же, что «поправили описание».
        if row["is_published"] != before["is_published"]:
            action = ActivityAction.PUBLISHED if row["is_published"] else ActivityAction.UNPUBLISHED
        else:
            action = ActivityAction.UPDATED
        await record_user_activity(
            self.repo.pool,
            action=action,
            entity_type=ActivityEntity.COMPANY_SERVICE,
            entity_id=service_id,
            company_id=company_id,
            metadata={"name": row["name"]},
        )
        _resync_company(self.repo.pool, company_id)
        return row

    async def delete_service(self, company_id: int, service_id: int) -> None:
        row = await self.repo.delete(company_id, service_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Услуга не найдена")
        schedule_release(self.repo.pool, *_image_urls(row.get("images")))
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.COMPANY_SERVICE,
            entity_id=service_id,
            company_id=company_id,
            metadata={"name": row["name"]},
        )
        _resync_company(self.repo.pool, company_id)

    async def upload_image(self, company_id: int, file: UploadFile) -> dict:
        """Загрузить фото услуги. Строку услуги не трогает: адрес уезжает в
        форму и сохраняется вместе с услугой — у новой услуги ещё нет id."""
        content_type = file.content_type or "image/jpeg"
        if content_type not in _ALLOWED_CONTENT_TYPES:
            raise HTTPException(
                status_code=400,
                detail="Недопустимый тип файла. Разрешены JPEG, PNG, WebP и HEIC",
            )
        ext = (file.filename or "photo.jpg").rsplit(".", 1)[-1].lower()
        result = await upload_image_stream(
            file=file,
            filename=f"company_{company_id}_service.{ext}",
            bucket=IMAGES_BUCKET,
            content_type=content_type,
            max_size=_MAX_IMAGE_SIZE,
            generate_thumbnail=True,
        )
        url = result["public_url"]
        return {"url": url, "thumbnail_url": result["variants"].get("thumbnail", url)}
