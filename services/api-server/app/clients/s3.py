"""S3 (Yandex Object Storage) клиент. Заменяет MediaBucket gRPC-клиент.

Сохраняет интерфейс app/clients/mediabucket.py: upload_image, upload_image_stream,
delete_file, rotate_file, get_file_info, init_client, close_client.
Файлы в публичном бакете; public_url — абсолютный и постоянный.
Один долгоживущий aioboto3-клиент на всё время жизни приложения:
init_client()/close_client() в lifecycle, операции берут его через _get_client()
(мокается в тестах).
"""
import asyncio
import contextlib
import hashlib
import re

import aioboto3
import sentry_sdk
from botocore.exceptions import ClientError
from fastapi import HTTPException
from PIL import Image

from app.clients.ntfy import notify
from app.config import settings
from app.utils import request_context
from app.utils.image_processing import (
    ImageProcessor,
    ProcessingParams,
    peek_extension,
    rotate_image,
)
from app.utils.logging import get_logger

logger = get_logger("clients.s3")


def _traced(op: str, name: str):
    """Отрезок трассы, только если трасса есть (NEC-589).

    Вне транзакции (фоновая задача, выборка сказала «нет») SDK положил бы
    отрезок в общую глобальную область, и две параллельные загрузки, выходя из
    `with` не в том порядке, в каком вошли, оставили бы там чужой отрезок —
    к нему потом прилипали бы заголовки трассы в сообщениях очередей.
    """
    if sentry_sdk.get_current_span() is None:
        return contextlib.nullcontext()
    return sentry_sdk.start_span(op=op, name=name)
_client = None
_client_cm = None

# Дефолты обработки (были в MediaBucket)
_MAX_W = 2000
_MAX_H = 2000
_THUMB_SIZE = 512

# Потолок одновременных обработок PIL на весь процесс. asyncio.to_thread сам по
# себе ничего не ограничивает (дефолтный пул — до 32 потоков), а каждая картинка
# держит распакованный битмап в памяти: десяток параллельных загрузок по 2000px
# уже сотни мегабайт, и это доступно любой аутентифицированной сессии. Семафор
# делает пик по памяти предсказуемым и превращает наплыв в очередь, а не в OOM.
_IMAGE_CONCURRENCY = 4
_IMAGE_SEM = asyncio.Semaphore(_IMAGE_CONCURRENCY)

# Размер превью входит в ключ: ключи контент-адресные (sha256 исходных байт),
# поэтому без размера в имени превью 200px и 512px одного файла дрались бы за
# один объект — побеждал бы залитый первым, а смена _THUMB_SIZE вообще ничего
# бы не меняла (head_object нашёл бы старый объект и пропустил заливку).
# Историческое имя без размера — превью 200px, залитые до этого разделения.
_LEGACY_THUMB_SUFFIX = "_thumb.webp"
_THUMB_RE = re.compile(r"_thumb\d*\.webp$")


def _thumb_suffix(size: int) -> str:
    return f"_thumb{size}.webp"


def _notify_limit_hit(reason: str, detail: str, *, filename: str, bucket: str) -> None:
    """Алерт в ntfy о срабатывании лимита обработки картинок.

    Главное в сообщении — кто это сделал: одиночный отказ обычно просто кривой
    файл, а серия от одного id — уже попытка положить сервис по памяти.
    """
    actor = request_context.describe_actor()
    route = request_context.get_route() or "вне запроса"
    notify(
        f"Отказ загрузки изображения: {reason}",
        f"{actor}\n"
        f"Эндпоинт: {route}\n"
        f"Папка: {bucket}\n"
        f"Файл: {filename}\n"
        f"Детали: {detail}",
        tags="warning",
    )


async def init_client() -> None:
    global _client, _client_cm
    if _client is None:
        session = aioboto3.Session()
        _client_cm = session.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT or None,
            region_name=settings.S3_REGION,
            aws_access_key_id=settings.S3_ACCESS_KEY,
            aws_secret_access_key=settings.S3_SECRET_KEY,
        )
        _client = await _client_cm.__aenter__()


async def close_client() -> None:
    global _client, _client_cm
    if _client_cm is not None:
        try:
            await _client_cm.__aexit__(None, None, None)
        except Exception as e:
            logger.warning(f"close_client failed | err={e}")
    _client = None
    _client_cm = None


def _get_client():
    """Вернуть долгоживущий S3-клиент (мокается в тестах)."""
    if _client is None:
        raise RuntimeError("S3 client not initialized")
    return _client


def key_from_url(url: str) -> str:
    """Ключ объекта из его публичного URL (URL'ы в БД абсолютные)."""
    prefix = settings.S3_PUBLIC_BASE + "/"
    if url.startswith(prefix):
        return url[len(prefix):]
    # запасной разбор: путь после /{bucket}/
    marker = f"/{settings.S3_BUCKET}/"
    i = url.find(marker)
    return url[i + len(marker):] if i != -1 else url


# Историческое имя: половина модуля зовёт его так.
_key_from_url = key_from_url


def key_stem(key: str) -> str:
    """Оригинал и превью дают один стем (`products/<sha>`).

    Ключ превью — это ключ оригинала с суффиксом, то есть одна и та же
    фотография в двух файлах. Всё, что решает судьбу объекта — «на него ещё
    ссылаются», «его можно удалить», — обязано считать их парой: удалить
    превью, оставив оригинал, значит получить карточку с битой картинкой при
    живом файле рядом. `scripts/cleanup_orphan_s3.py` считает сирот по тому же
    стему и зовёт эту же функцию.
    """
    thumb = _THUMB_RE.search(key)
    if thumb:
        return key[: thumb.start()]
    head, dot, ext = key.rpartition(".")
    return head if dot and "/" not in ext else key


def _content_type_for(ext: str, fallback: str = "application/octet-stream") -> str:
    return {".jpg": "image/jpeg", ".png": "image/png",
            ".webp": "image/webp", ".gif": "image/gif"}.get(ext, fallback)


async def _put(key: str, data: bytes, content_type: str, *, content_disposition: str | None = None) -> None:
    c = _get_client()
    kwargs = {"ContentDisposition": content_disposition} if content_disposition else {}
    await c.put_object(Bucket=settings.S3_BUCKET, Key=key,
                       Body=data, ContentType=content_type, **kwargs)


# Не-изображения, которые upload_image разрешено заливать как есть (passthrough).
# Расширение выводится из этого списка, а не из клиентского filename — иначе
# клиент выбирает расширение объекта в публичном бакете сам (.html/.svg и т.п.).
# Content-Type в S3 всегда application/octet-stream, а не то, что прислал клиент:
# бакет публичный, и отданный как есть text/html или image/svg+xml — готовый XSS.
_PASSTHROUGH_EXT_BY_TYPE = {"application/pdf": ".pdf"}


async def _object_exists(key: str) -> bool:
    """True, если объект уже лежит в бакете (тогда повторную заливку пропускаем)."""
    c = _get_client()
    try:
        await c.head_object(Bucket=settings.S3_BUCKET, Key=key)
        return True
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


async def _cached_upload(
    file_id: str, bucket: str, generate_thumbnail: bool,
    thumbnail_size: int, file_bytes: bytes,
) -> dict | None:
    """Готовый результат, если всё нужное уже в бакете; иначе None (обрабатываем).

    Требуем наличия и оригинала, и превью: если превью нет (старый объект залит
    без него либо с другим размером), идём обычным путём и дозаливаем недостающее.
    """
    ext = peek_extension(file_bytes)
    if ext is None:
        return None
    key = f"{bucket}/{file_id}{ext}"
    if not await _object_exists(key):
        return None
    variants: dict[str, str] = {}
    if generate_thumbnail:
        thumb_key = f"{bucket}/{file_id}{_thumb_suffix(thumbnail_size)}"
        if not await _object_exists(thumb_key):
            return None
        variants["thumbnail"] = f"{settings.S3_PUBLIC_BASE}/{thumb_key}"
    return {"public_url": f"{settings.S3_PUBLIC_BASE}/{key}", "variants": variants}


async def upload_image(
    file_bytes: bytes, filename: str, bucket: str, content_type: str, *,
    generate_thumbnail: bool = False, ttl_seconds: int = 0,
    thumbnail_size: int = _THUMB_SIZE,
) -> dict:
    """Обработать и залить изображение в S3. Возврат: {public_url, variants}.

    Не-изображения (по content_type) заливаются как есть, без PIL и превью.
    thumbnail_size — сторона превью в px (дефолт 200; крупнее для карточек,
    где превью показывается большим).
    """
    file_id = hashlib.sha256(file_bytes).hexdigest()
    try:
        if not content_type.startswith("image/"):
            ext = _PASSTHROUGH_EXT_BY_TYPE.get(content_type)
            if ext is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"Недопустимый тип файла: {content_type}")
            key = f"{bucket}/{file_id}{ext}"
            if not await _object_exists(key):
                await _put(key, file_bytes, "application/octet-stream",
                           content_disposition="attachment")
            public_url = f"{settings.S3_PUBLIC_BASE}/{key}"
            logger.info(f"upload_image | bucket={bucket} public_url={public_url}")
            return {"public_url": public_url, "variants": {}}

        # Быстрый путь: ключ выводится из заголовка (Image.open не декодирует
        # пиксели), и если всё нужное уже в бакете — PIL не запускаем вовсе.
        # Ключи контент-адресные, так что совпадение хеша означает те же байты.
        cached = await _cached_upload(
            file_id, bucket, generate_thumbnail, thumbnail_size, file_bytes)
        if cached is not None:
            logger.info(f"upload_image | bucket={bucket} cached "
                        f"public_url={cached['public_url']}")
            return cached

        params = ProcessingParams(_MAX_W, _MAX_H, generate_thumbnail, thumbnail_size)
        async with _IMAGE_SEM:
            # Время в потоке трасса иначе видит дырой между отрезками S3.
            with _traced("image.process", f"process {bucket}"):
                if generate_thumbnail:
                    main, ext, thumb = await asyncio.to_thread(
                        ImageProcessor.process_with_thumbnail, file_bytes, params)
                else:
                    main, ext = await asyncio.to_thread(
                        ImageProcessor.process, file_bytes, params)
                    thumb = None

        key = f"{bucket}/{file_id}{ext}"
        if not await _object_exists(key):
            await _put(key, main, _content_type_for(ext, fallback=content_type))
        public_url = f"{settings.S3_PUBLIC_BASE}/{key}"
        variants: dict[str, str] = {}
        if thumb is not None:
            thumb_key = f"{bucket}/{file_id}{_thumb_suffix(thumbnail_size)}"
            if not await _object_exists(thumb_key):
                await _put(thumb_key, thumb, "image/webp")
            variants["thumbnail"] = f"{settings.S3_PUBLIC_BASE}/{thumb_key}"
    except HTTPException:
        raise
    except Image.DecompressionBombError as e:
        # Кривой ввод клиента, а не сбой хранилища: 400, и в лог как warning —
        # иначе поток таких загрузок выглядит как авария S3 и жжёт квоту Sentry.
        logger.warning(f"upload_image bomb | bucket={bucket} filename={filename} err={e}")
        _notify_limit_hit("decompression bomb", str(e), filename=filename, bucket=bucket)
        raise HTTPException(
            status_code=400,
            detail="Изображение слишком большое: превышен лимит по числу пикселей")
    except Exception as e:
        logger.error(f"upload_image bucket={bucket} filename={filename} err={e}")
        raise HTTPException(status_code=502, detail="Ошибка хранилища файлов")
    logger.info(f"upload_image | bucket={bucket} public_url={public_url}")
    return {"public_url": public_url, "variants": variants}


async def upload_image_stream(
    *, file, filename: str, bucket: str, content_type: str, max_size: int,
    generate_thumbnail: bool = False, ttl_seconds: int = 0,
    thumbnail_size: int = _THUMB_SIZE,
) -> dict:
    """Прочитать async file-like с лимитом и делегировать в upload_image."""
    chunks, total = [], 0
    while True:
        chunk = await file.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_size:
            logger.warning(f"upload_image_stream oversize | bucket={bucket} "
                           f"filename={filename} limit={max_size}")
            _notify_limit_hit(
                "превышен размер файла",
                f"прочитано больше {max_size // (1024 * 1024)} МБ, чтение прервано",
                filename=filename, bucket=bucket)
            raise HTTPException(
                status_code=400,
                detail=f"Размер файла превышает {max_size // (1024 * 1024)} МБ")
        chunks.append(chunk)
    return await upload_image(
        b"".join(chunks), filename, bucket, content_type,
        generate_thumbnail=generate_thumbnail, ttl_seconds=ttl_seconds,
        thumbnail_size=thumbnail_size)


_UPLOAD_POST_TTL_SECONDS = 900  # 15 минут — достаточно на сотни МБ по мобильной сети


async def generate_upload_post(
    *, key: str, content_type: str, max_size: int, ttl_seconds: int = _UPLOAD_POST_TTL_SECONDS,
) -> dict:
    """Подписать POST на один конкретный ключ S3 — клиент грузит файл напрямую,
    api-server байты не видит. content-length-range и Content-Type — условия
    подписи, S3 сам отклонит объект не того размера/типа.

    Возврат: {"url": ..., "fields": {...}} — то, что нужно отдать клиенту
    для multipart/form-data POST прямо в S3.
    """
    c = _get_client()
    # generate_presigned_post — чистое подписывание без сетевого вызова, и в
    # некоторых версиях aiobotocore/aioboto3 остаётся синхронной даже на
    # асинхронном клиенте (не корутина) — await упал бы с TypeError.
    post = c.generate_presigned_post(
        Bucket=settings.S3_BUCKET,
        Key=key,
        Fields={"Content-Type": content_type},
        Conditions=[
            {"Content-Type": content_type},
            ["content-length-range", 1, max_size],
        ],
        ExpiresIn=ttl_seconds,
    )
    if asyncio.iscoroutine(post):
        post = await post
    logger.info(f"generate_upload_post | key={key} content_type={content_type}")
    return post


async def generate_video_upload_post(
    *, key: str, content_type: str, max_size: int,
) -> dict:
    """Presigned POST для исходника видео — обёртка над generate_upload_post."""
    return await generate_upload_post(key=key, content_type=content_type, max_size=max_size)


async def delete_file(url: str) -> bool:
    """Удалить объект и парные превью. Отсутствие объекта — не ошибка.

    Превью сносим во всех известных именованиях: текущее `_thumb{size}.webp` и
    историческое `_thumb.webp` (200px, до вынесения размера в ключ). Иначе смена
    _THUMB_SIZE оставляла бы в бакете неудаляемый мусор.
    """
    if not url:
        return False
    key = _key_from_url(url)
    try:
        c = _get_client()
        # Парные превью удаляем первыми, основной объект — последним, чтобы
        # ключ основного объекта был «последним словом» операции.
        if not _THUMB_RE.search(key):
            stem = key.rsplit(".", 1)[0]
            for suffix in (_thumb_suffix(_THUMB_SIZE), _LEGACY_THUMB_SUFFIX):
                await c.delete_object(Bucket=settings.S3_BUCKET, Key=f"{stem}{suffix}")
        await c.delete_object(Bucket=settings.S3_BUCKET, Key=key)
        logger.info(f"delete_file | key={key}")
        return True
    except Exception as e:
        logger.warning(f"delete_file failed | url={url} err={e}")
        return False


# Жёсткий предел DeleteObjects — столько ключей влезает в один запрос.
_DELETE_BATCH = 1000


async def delete_keys(keys: list[str]) -> list[dict]:
    """Удалить объекты по ключам пачками. Вернуть манифест удалённого.

    Возвращает по записи на **успешно удалённый** ключ: `{"key",
    "delete_marker_version_id"}`; отказы остаются в логе (частичное удаление
    штатно — на оставшиеся объекты ссылок уже нет).
    `delete_marker_version_id` — то, ради чего здесь не переиспользуется
    `delete_file`: на бакете с версионированием DELETE не стирает объект, а
    ставит delete-marker, и **VersionId этого маркера S3 отдаёт ровно один
    раз — в ответе на удаление**. Без него снять маркер потом можно только
    перебором версий каждого ключа. На бакете без версионирования поле пустое,
    и это честный признак «вернуть нельзя».

    Парные превью здесь не достраиваются (в отличие от `delete_file`): ключи
    превью лежат в БД отдельными колонками и приезжают сюда наравне с
    оригиналами. Достраивание добавило бы delete-marker'ы на несуществующие
    объекты.

    Ошибки не поднимаются наверх: вызывающий (удаление аккаунта) уже сделал
    записи невидимыми, и недоступное хранилище не должно отменять удаление.
    """
    if not keys:
        return []
    entries: list[dict] = []
    try:
        c = _get_client()
    except RuntimeError as e:
        logger.warning(f"delete_keys skipped | keys={len(keys)} err={e}")
        return entries
    # dict.fromkeys, а не set: порядок ключей сохраняется, и манифест читается
    # как список удалённого, а не как случайная выборка.
    unique = list(dict.fromkeys(k for k in keys if k))
    for i in range(0, len(unique), _DELETE_BATCH):
        batch = unique[i : i + _DELETE_BATCH]
        try:
            resp = await c.delete_objects(
                Bucket=settings.S3_BUCKET,
                Delete={"Objects": [{"Key": k} for k in batch], "Quiet": False},
            )
        except Exception as e:
            logger.warning(f"delete_keys batch failed | size={len(batch)} err={e}")
            continue
        for d in resp.get("Deleted") or []:
            entries.append({
                "key": d["Key"],
                "delete_marker_version_id": d.get("DeleteMarkerVersionId"),
            })
        for err in (resp.get("Errors") or [])[:5]:
            logger.warning(
                f"delete_keys error | key={err.get('Key')} "
                f"code={err.get('Code')} msg={err.get('Message')}"
            )
    logger.info(f"delete_keys | requested={len(unique)} deleted={len(entries)}")
    return entries


async def restore_keys(entries: list[dict]) -> int:
    """Вернуть объекты, снятые `delete_keys`: снять delete-marker'ы.

    Удаление маркера по его VersionId делает текущей прежнюю версию объекта, и
    URL снова отдаёт файл. Записи без `delete_marker_version_id` пропускаются:
    бакет был без версионирования, возвращать нечего.
    """
    restorable = [e for e in entries if e.get("delete_marker_version_id")]
    if not restorable:
        return 0
    try:
        c = _get_client()
    except RuntimeError as e:
        logger.warning(f"restore_keys skipped | entries={len(entries)} err={e}")
        return 0
    restored = 0
    for entry in restorable:
        try:
            await c.delete_object(
                Bucket=settings.S3_BUCKET,
                Key=entry["key"],
                VersionId=entry["delete_marker_version_id"],
            )
            restored += 1
        except Exception as e:
            logger.warning(f"restore_keys failed | key={entry['key']} err={e}")
    logger.info(f"restore_keys | requested={len(restorable)} restored={restored}")
    return restored


async def bucket_versioning() -> str:
    """Статус версионирования бакета: Enabled / Suspended / Disabled / Unknown.

    Спрашивается перед удалением ради одной строчки в логе: на бакете без
    версионирования удаление аккаунта необратимо, и это должно быть видно в
    момент, когда оно произошло, а не через месяц при попытке восстановления.
    """
    try:
        c = _get_client()
        resp = await c.get_bucket_versioning(Bucket=settings.S3_BUCKET)
        return resp.get("Status") or "Disabled"
    except Exception as e:
        logger.warning(f"bucket_versioning failed | err={e}")
        return "Unknown"


async def delete_prefix_entries(prefix: str) -> list[dict]:
    """`delete_prefix`, но с манифестом delete-marker'ов (см. `delete_keys`).

    Листинг постраничный, удаление — пачками DeleteObjects по 1000 ключей
    (жёсткий предел S3): один запрос на страницу вместо запроса на сегмент, а
    сегментов у минутного ролика сотни.
    """
    if not prefix:
        return []
    entries: list[dict] = []
    try:
        c = _get_client()
        paginator = c.get_paginator("list_objects_v2")
        async for page in paginator.paginate(Bucket=settings.S3_BUCKET, Prefix=prefix):
            keys = [obj["Key"] for obj in page.get("Contents", [])]
            if not keys:
                continue
            entries.extend(await delete_keys(keys))
    except Exception as e:
        logger.warning(
            f"delete_prefix failed | prefix={prefix} deleted={len(entries)} err={e}"
        )
        return entries
    logger.info(f"delete_prefix | prefix={prefix} deleted={len(entries)}")
    return entries


async def delete_prefix(prefix: str) -> int:
    """Удалить все объекты с данным префиксом ключа. Возвращает число удалённых.

    Нужна там, где имена объектов придумывает не api-server: HLS-лестницу
    (плейлисты + сегменты) раскладывает транскодер, и сколько там файлов и как
    они называются, здесь неизвестно — точечный delete_file по ключу не годится.

    Ошибка не поднимается наверх, а логируется: вызывающий (удаление видео)
    уже сделал запись недоступной в БД, и падать из-за недоступного хранилища
    ему поздно. Частичное удаление тоже штатно — оставшиеся объекты просто
    осиротеют, ссылок на них уже нет.
    """
    return len(await delete_prefix_entries(prefix))


async def rotate_file(url: str, degrees: int) -> bool:
    """Скачать, повернуть без потерь, перезалить тем же key. URL не меняется."""
    key = _key_from_url(url)
    try:
        c = _get_client()
        obj = await c.get_object(Bucket=settings.S3_BUCKET, Key=key)
        data = await obj["Body"].read()
        async with _IMAGE_SEM:
            with _traced("image.process", "rotate"):
                rotated, ext = await asyncio.to_thread(rotate_image, data, degrees)
        await _put(key, rotated, _content_type_for(ext))
    except HTTPException:
        raise
    except Image.DecompressionBombError as e:
        # Объект уже в бакете (залит до появления лимита) — повернуть его нечем,
        # но это не сбой хранилища и повторять запрос смысла нет.
        logger.warning(f"rotate_file bomb | key={key} err={e}")
        _notify_limit_hit("decompression bomb (поворот)", str(e),
                          filename=key, bucket="rotate")
        raise HTTPException(
            status_code=400,
            detail="Изображение слишком большое для обработки")
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code")
        if code in ("NoSuchKey", "404"):
            raise HTTPException(status_code=404, detail="Файл не найден в хранилище")
        logger.error(f"rotate_file url={url} degrees={degrees} err={e}")
        raise HTTPException(status_code=502, detail="Ошибка хранилища файлов")
    except Exception as e:
        logger.error(f"rotate_file url={url} degrees={degrees} err={e}")
        raise HTTPException(status_code=502, detail="Ошибка хранилища файлов")
    logger.info(f"rotate_file | key={key} degrees={degrees}")
    return True


async def copy_file(source_url: str, dest_key: str) -> str:
    """Скопировать объект внутри бакета. Возвращает публичный URL копии.

    Копирование выполняет сам S3 (CopyObject) — байты не проходят через
    api-server, поэтому цена операции не зависит от размера файла (важно для
    видео в сотни МБ).

    Используется, чтобы вывести подтверждённый файл из-под клиентской подписи:
    presigned POST подписан на staging-ключ, а всё остальное ссылается на копию,
    записать в которую клиент не может (см. VideoPostService.confirm_upload).
    """
    source_key = _key_from_url(source_url)
    try:
        c = _get_client()
        await c.copy_object(
            Bucket=settings.S3_BUCKET,
            CopySource={"Bucket": settings.S3_BUCKET, "Key": source_key},
            Key=dest_key,
        )
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code")
        if code in ("NoSuchKey", "404"):
            raise HTTPException(status_code=404, detail="Файл не найден в хранилище")
        logger.error(f"copy_file src={source_key} dst={dest_key} err={e}")
        raise HTTPException(status_code=502, detail="Ошибка хранилища файлов")
    except Exception as e:
        logger.error(f"copy_file src={source_key} dst={dest_key} err={e}")
        raise HTTPException(status_code=502, detail="Ошибка хранилища файлов")
    logger.info(f"copy_file | src={source_key} dst={dest_key}")
    return f"{settings.S3_PUBLIC_BASE}/{dest_key}"


class StorageUnavailable(Exception):
    """Хранилище не ответило: про наличие объекта ничего не известно."""


async def head_file(url: str) -> dict | None:
    """HEAD объекта. None — объекта нет, StorageUnavailable — S3 не смог ответить."""
    key = _key_from_url(url)
    try:
        c = _get_client()
        head = await c.head_object(Bucket=settings.S3_BUCKET, Key=key)
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return None
        raise StorageUnavailable(str(e)) from e
    except Exception as e:
        raise StorageUnavailable(str(e)) from e
    return {"url": url, "public_url": url,
            "size": head.get("ContentLength", 0),
            "content_type": head.get("ContentType", "")}


async def get_file_info(url: str) -> dict | None:
    """HEAD объекта. None если не найден или S3 не ответил: для вызывающего это одно и то же."""
    try:
        return await head_file(url)
    except StorageUnavailable:
        return None
