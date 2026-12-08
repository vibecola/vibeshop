"""Файлы комплектации (NEC-616): загрузка сразу при выборе, привязка при сохранении.

Как фото проектов портфолио: файл уходит в бакет, как только его выбрали, в БД при этом
ничего не пишется, а проект или заявка при сохранении присылают адреса, и только тогда
появляются строки. Так файл грузится и у заявки, которой ещё нет, а загрузку человек видит
на плитке сразу, а не после «Далее».

Картинки идут через api-server (EXIF, ресайз, превью, защита от bomb) в `procurement/{sha}`.
PDF до 50 МБ не влезает в лимит nginx и грузится напрямую в S3 по подписанной форме, ключ
`procurement/pdf/{uuid}.pdf`. Адреса при привязке пишет клиент, поэтому они сверяются:
папка бакета, превью от того же оригинала, объект на месте, у PDF — тип и размер по HEAD.

Загруженный и не привязанный файл (убрали до сохранения, ушли со страницы) остаётся в бакете
без строки — его собирает `cleanup_orphan_s3`, как у портфолио. `reap_pending` снимает строки
`pending` прежней схемы (init/confirm); новых таких не появляется.

Все файлы — общие файлы проекта (`request_id IS NULL`), до 20: фото, планы, референсы. Их видит
компания с доступом к одной из заявок этого проекта.
"""

from __future__ import annotations

import asyncpg
from fastapi import HTTPException, UploadFile

from app.clients import s3
from app.models.procurement import (
    MAX_FILES_PER_PROJECT,
    FileInitRequest,
    FileOrder,
    PdfUploadResponse,
    ProjectFileResponse,
    UploadedFile,
    UploadedFileResponse,
)
from app.repositories.procurement import ProcurementRepository
from app.services import procurement_uploads
from app.services.file_release import schedule_release
from app.services.procurement_designer import ProcurementDesignerService
from app.services.procurement_uploads import bad_file, verify_uploaded
from app.utils.logging import get_logger

logger = get_logger("services.procurement_files")

PENDING_TTL_SECONDS = 3600

_FIELDS = tuple(ProjectFileResponse.model_fields)


def file_response(row: dict) -> ProjectFileResponse:
    return ProjectFileResponse(**{k: row.get(k) for k in _FIELDS})


class ProcurementFilesService:
    def __init__(self, pool: asyncpg.Pool, repo: ProcurementRepository, designer: ProcurementDesignerService):
        self.pool = pool
        self.repo = repo
        self.designer = designer

    async def _own_project(self, user: dict, project_id: int) -> dict:
        specialist = await self.designer._specialist(user)
        return await self.designer._own_project(project_id, specialist)

    async def _changed(self, project_id: int) -> None:
        """Оповестить аудиторию каждой открытой заявки об изменении материалов."""
        for request in await self.repo.list_project_requests(project_id):
            if request["status"] == "open":
                self.designer._signal(request["id"], "request_updated", to="audience")

    # ------------------------------------------------------------------
    # Загрузка: только бакет, строк в БД нет
    # ------------------------------------------------------------------
    async def upload_image(self, user: dict, file: UploadFile) -> UploadedFileResponse:
        await self.designer._specialist(user)
        return await procurement_uploads.upload_image(file)

    async def init_pdf(self, user: dict, body: FileInitRequest) -> PdfUploadResponse:
        await self.designer._specialist(user)
        return await procurement_uploads.init_pdf()

    # ------------------------------------------------------------------
    # Привязка, удаление, порядок
    # ------------------------------------------------------------------
    async def _attach(
        self, project_id: int, request_id: int | None, files: list[UploadedFile], limit: int, limit_text: str
    ) -> list[ProjectFileResponse]:
        rows = await verify_uploaded(files)
        if await self.repo.attach_files(project_id, request_id, rows, max_files=limit) is None:
            raise bad_file(limit_text)
        return [file_response(f) for f in await self.repo.list_files(project_id, request_id)]

    async def attach_to_project(
        self, user: dict, project_id: int, files: list[UploadedFile]
    ) -> list[ProjectFileResponse]:
        project = await self._own_project(user, project_id)
        if project["status"] != "active":
            raise HTTPException(status_code=409, detail="Проект закрыт")
        result = await self._attach(
            project_id, None, files, MAX_FILES_PER_PROJECT, f"Не больше {MAX_FILES_PER_PROJECT} файлов в проекте"
        )
        await self._changed(project_id)
        return result

    async def _delete(self, project_id: int, request_id: int | None, file_id: int) -> None:
        row = await self.repo.delete_file(file_id, project_id, request_id)
        if not row:
            raise HTTPException(status_code=404, detail="Файл не найден")
        schedule_release(self.pool, row["url"], row.get("thumbnail_url"))

    async def delete(self, user: dict, project_id: int, file_id: int) -> None:
        await self._own_project(user, project_id)
        await self._delete(project_id, None, file_id)
        await self._changed(project_id)

    async def _reorder(self, project_id: int, request_id: int | None, body: FileOrder) -> list[ProjectFileResponse]:
        own = {f["id"] for f in await self.repo.list_files(project_id, request_id)}
        if len(set(body.file_ids)) != len(body.file_ids) or not set(body.file_ids) <= own:
            raise HTTPException(status_code=422, detail="Список содержит чужие файлы")
        await self.repo.reorder_files(project_id, body.file_ids, request_id)
        return [file_response(f) for f in await self.repo.list_files(project_id, request_id)]

    async def reorder(self, user: dict, project_id: int, body: FileOrder) -> list[ProjectFileResponse]:
        await self._own_project(user, project_id)
        return await self._reorder(project_id, None, body)

    async def reap_pending(self) -> int:
        """Снять брошенные `pending` прежней схемы. Строка раньше объекта: подтверждённую запрос не тронет.

        Иначе поздний `confirm` между удалением объекта и строки оставил бы `ready` без файла.
        Цена — не удалившийся объект больше не найти по строке: его заберёт cleanup_orphan_s3.
        """
        reaped = 0
        for row in await self.repo.list_stale_pending_files(PENDING_TTL_SECONDS):
            try:
                if not await self.repo.delete_pending_file(row["id"]):
                    continue
                reaped += 1
                if not await s3.delete_file(row["url"]):
                    logger.warning(f"Комплектация: файл снятой строки {row['id']} остался в бакете: {row['url']}")
            except Exception:
                logger.exception(f"Комплектация: не удалось снять pending-файл {row['id']}")
        return reaped
