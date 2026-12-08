"""Проверка файлов комплектации, загруженных заранее и присланных при сохранении.

Отдельно от `procurement_files`: создание заявки привязывает её файлы в своей транзакции,
а `procurement_files` сам зависит от сервиса дизайнера.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, UploadFile

from app.clients import s3
from app.config import settings
from app.models.procurement import FileKind, PdfUploadResponse, UploadedFile, UploadedFileResponse
from app.services.file_release import missing_files
from app.utils.logging import get_logger

logger = get_logger("services.procurement_uploads")

IMAGES_BUCKET = "procurement"
PDF_FOLDER = "procurement/pdf"
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PDF_BYTES = 50 * 1024 * 1024
IMAGE_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}


def bad_file(detail: str) -> HTTPException:
    return HTTPException(status_code=422, detail=detail)


async def verify_uploaded(files: list[UploadedFile]) -> list[dict]:
    """Сверить присланные адреса с бакетом; строки для вставки с размером PDF из HEAD.

    Адрес пишет клиент, а компания увидит файл как материал заявки: без проверки туда можно
    было бы вписать любой файл интернета или чужой файл из соседней папки бакета. Кто именно
    загружал фото, не проверяется и не нужно: ключ адресуется содержимым.
    """
    images_prefix = f"{settings.S3_PUBLIC_BASE}/{IMAGES_BUCKET}/"
    pdf_prefix = f"{settings.S3_PUBLIC_BASE}/{PDF_FOLDER}/"
    seen: set[str] = set()
    for f in files:
        if f.url in seen:
            raise bad_file("Один файл добавлен дважды")
        seen.add(f.url)
        if f.kind == FileKind.PDF:
            if not f.url.startswith(pdf_prefix) or not f.url.endswith(".pdf") or f.thumbnail_url:
                raise bad_file("Файл нужно загрузить заново: адрес не наш")
            continue
        if not f.url.startswith(images_prefix) or f.url.startswith(pdf_prefix):
            raise bad_file("Файл нужно загрузить заново: адрес не наш")
        if f.thumbnail_url and (
            not f.thumbnail_url.startswith(images_prefix)
            or s3.key_stem(s3.key_from_url(f.url)) != s3.key_stem(s3.key_from_url(f.thumbnail_url))
        ):
            raise bad_file("Превью фото не совпадает с оригиналом")

    images = [f.url for f in files if f.kind == FileKind.IMAGE]
    # Между загрузкой и сохранением фото могло быть освобождено чужим удалением тех же байтов.
    if images and await missing_files(images):
        raise bad_file("Фото нужно загрузить заново: файл не найден")

    rows = []
    for f in files:
        size = 0
        if f.kind == FileKind.PDF:
            try:
                info = await s3.head_file(f.url)
            except s3.StorageUnavailable:
                logger.warning("Комплектация: HEAD PDF не прошёл", exc_info=True)
                raise HTTPException(status_code=503, detail="Хранилище недоступно, попробуйте ещё раз") from None
            if info is None:
                raise bad_file(f"«{f.original_name}» не загрузился, добавьте его ещё раз")
            if info["content_type"] != "application/pdf" or info["size"] > MAX_PDF_BYTES:
                raise bad_file(f"«{f.original_name}» не прошёл проверку")
            size = int(info["size"])
        rows.append({**f.model_dump(mode="json"), "size_bytes": size})
    return rows


async def upload_image(file: UploadFile) -> UploadedFileResponse:
    """Картинка в бакет через обработку (поворот, ресайз, превью); строки в БД нет.

    Общая для дизайнера (файлы заявки) и компании (фото своей позиции): права проверяет вызывающий.
    """
    content_type = (file.content_type or "").lower()
    if content_type not in IMAGE_CONTENT_TYPES:
        raise HTTPException(
            status_code=415, detail="Поддерживаются JPG, PNG, WebP, HEIC и PDF через отдельную загрузку"
        )
    name = file.filename or "photo"
    result = await s3.upload_image_stream(
        file=file,
        filename=name,
        bucket=IMAGES_BUCKET,
        content_type=content_type,
        max_size=MAX_IMAGE_BYTES,
        generate_thumbnail=True,
    )
    return UploadedFileResponse(
        url=result["public_url"],
        thumbnail_url=result["variants"].get("thumbnail"),
        kind=FileKind.IMAGE,
        original_name=name[:200],
        size_bytes=getattr(file, "size", None) or 0,
    )


async def init_pdf() -> PdfUploadResponse:
    """Подписанная форма для прямой загрузки PDF в S3 и адрес будущего файла."""
    key = f"{PDF_FOLDER}/{uuid.uuid4()}.pdf"
    post = await s3.generate_upload_post(key=key, content_type="application/pdf", max_size=MAX_PDF_BYTES)
    return PdfUploadResponse(url=post["url"], fields=post["fields"], file_url=f"{settings.S3_PUBLIC_BASE}/{key}")
