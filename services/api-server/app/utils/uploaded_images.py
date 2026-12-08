"""Проверка адресов фото, которые клиент загрузил заранее и прислал при сохранении.

Один и тот же порядок в нескольких формах: услуги компании, проекты
специалиста, логотип компании и портрет специалиста грузят фото сразу при
выборе (`upload_image_stream` в свою папку бакета, в БД ничего), а при
сохранении присылают адреса. Адрес в теле пишет клиент, и
показывает его приложение как фото этой карточки: без проверки туда можно было
бы вписать любой файл интернета или файл из соседней папки бакета.

Кто именно загружал файл, не проверяется и не нужно: ключ адресуется
содержимым, и тот же адрес получит любой, кто загрузит те же байты.
"""

from fastapi import HTTPException

from app.clients.s3 import key_from_url, key_stem
from app.config import settings


def check_own_file(url: str, folder: str) -> None:
    """Адрес — файл ровно из папки `folder/` нашего бакета, не из вложенной.

    Для картинок, у которых превью не выводится из оригинала: кружок портрета
    специалиста обрезает клиент, у него свой хеш и своя папка, и
    `check_own_images` (превью — от того же оригинала) к нему неприменима.
    """
    prefix = f"{settings.S3_PUBLIC_BASE}/{folder}/"
    name = url[len(prefix):] if url.startswith(prefix) else ""
    if not name or "/" in name:
        raise HTTPException(status_code=422, detail="Фото нужно загрузить заново: адрес не наш")


def check_own_images(images: list[dict], folder: str, *, url_key: str = "url") -> None:
    """Только свои адреса из `folder/`, превью — от того же оригинала, без повторов.

    `url_key` — имя поля с адресом оригинала (`url` у услуг, `image_url` у
    проектов); превью всегда в `thumbnail_url`.
    """
    prefix = f"{settings.S3_PUBLIC_BASE}/{folder}/"
    seen: set[str] = set()
    for image in images:
        url, thumb = image[url_key], image["thumbnail_url"]
        if not url.startswith(prefix) or not thumb.startswith(prefix):
            raise HTTPException(
                status_code=422, detail="Фото нужно загрузить заново: адрес не наш"
            )
        if key_stem(key_from_url(url)) != key_stem(key_from_url(thumb)):
            raise HTTPException(status_code=422, detail="Превью фото не совпадает с оригиналом")
        if url in seen:
            raise HTTPException(status_code=422, detail="Одно фото добавлено дважды")
        seen.add(url)


def check_own_plans(plans: list[dict], folder: str) -> None:
    """Планировки, загруженные заранее: те же правила, что у фото, плюс PDF.

    У изображения превью обязательно и от того же оригинала; у PDF превью нет,
    и адрес обязан кончаться на `.pdf` — иначе фото под видом PDF показывалось
    бы в редакторе карточкой файла, а PDF под видом фото — сломанной картинкой.
    """
    prefix = f"{settings.S3_PUBLIC_BASE}/{folder}/"
    seen: set[str] = set()
    for plan in plans:
        url, thumb = plan["file_url"], plan.get("thumbnail_url")
        is_pdf = plan["content_type"] == "application/pdf"
        if not url.startswith(prefix) or (thumb is not None and not thumb.startswith(prefix)):
            raise HTTPException(
                status_code=422, detail="Файл нужно загрузить заново: адрес не наш"
            )
        if is_pdf != url.lower().endswith(".pdf"):
            raise HTTPException(status_code=422, detail="Тип файла не совпадает с загруженным")
        if is_pdf and thumb is not None:
            raise HTTPException(status_code=422, detail="У PDF не бывает превью")
        if not is_pdf and (thumb is None or key_stem(key_from_url(url)) != key_stem(key_from_url(thumb))):
            raise HTTPException(status_code=422, detail="Превью планировки не совпадает с оригиналом")
        if url in seen:
            raise HTTPException(status_code=422, detail="Один файл добавлен дважды")
        seen.add(url)
