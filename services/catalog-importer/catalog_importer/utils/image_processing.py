import io
from dataclasses import dataclass

from PIL import Image, ImageOps
from PIL.JpegImagePlugin import get_sampling
from pillow_heif import register_heif_opener

# Учим Pillow открывать HEIC/HEIF. iPhone снимает в нём по умолчанию («High
# Efficiency» в настройках камеры), и без этого снимок с айфона отвергался бы
# ещё на открытии — при том что прислать его пользователю не стоит ничего.
# Импорт жёсткий, а не в try/except: модуль побайтово одинаков в api-server и
# catalog-importer, и «тихо не поддерживаем» в одном из них — это ровно то
# расхождение, которое сторожит tests/test_s3_parity.py. Регистрация идёт на
# уровне модуля: Image.open вызывается и мимо наших функций.
register_heif_opener()

# Защита от decompression bomb. PIL по умолчанию декодирует любой заявленный
# в заголовке размер: PNG в сотню килобайт разворачивается в гигабайты RGB и
# кладёт процесс по памяти — принимающему эндпоинту хватает обычной сессии.
# 50 Мпикс — это ~150 МБ RGB на картинку; при _IMAGE_SEM=4 в clients/s3.py пик
# по памяти держится в пределах mem_limit контейнера.
#
# Лимит меряет ПАМЯТЬ, а не размер снимка: проверяется то, что реально ляжет в
# битмап после масштабного декодирования (см. open_image_scaled), а не число
# пикселей в заголовке. Иначе под нож попадали легальные кадры — квадратный
# студийный 8К это 64 Мпикс, телефонный сенсор на 108 Мпикс даёт 12032x9024, —
# при том что бомбой является не большой файл, а файл с огромным отношением
# пикселей к байтам.
MAX_IMAGE_PIXELS = 50_000_000

# Максимальный масштаб, в котором JPEG умеет разжаться сразу (1/2, 1/4, 1/8).
_MAX_DRAFT_SCALE = 8

# Страховка Pillow на путях мимо наших функций. Меряет заголовок, поэтому
# держать её равной MAX_IMAGE_PIXELS нельзя: жёсткий порог Pillow — 2× от этого
# значения, и он бьёт ДО draft, то есть по снимку, который в память целиком и
# не собирался. Потолок здесь — худший случай нашего же лимита: столько пикселей
# в заголовке может быть у файла, который после разжатия в 1/8 всё ещё уложится
# в MAX_IMAGE_PIXELS. Настоящий страж — open_image/open_image_scaled ниже, через
# них проходят все точки декодирования.
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS * _MAX_DRAFT_SCALE**2

# Контейнеры, которые всегда пересобираются в обычный JPEG.
#
# MPO — многокадровый JPEG, которым телефоны помечают некоторые режимы съёмки.
# HEIF/HEIC — формат съёмки айфона по умолчанию.
#
# Ни тот, ни другой нельзя ни отдать as-is, ни назвать своим расширением: файл
# с ".mpo" или ".heic" в публичном бакете не покажет ни браузер, ни почтовый
# клиент, а хранить снимок, который нельзя открыть, незачем. Расширение при
# этом обязано быть выведено одинаково в трёх местах (peek_extension, process,
# process_with_thumbnail) — разойдутся, и один файл ляжет в S3 под двумя
# ключами.
_JPEG_CONTAINERS = frozenset({"MPO", "HEIF", "HEIC"})

# Форматы, которые мы вообще согласны разбирать. Картинки приходят из форм и из
# фидов поставщиков, а Image.open без списка пробует все плагины Pillow: EPS,
# PDF, TIFF, FlashPix и прочие, в которых живёт большинство уязвимостей Pillow
# и которых нам никто всерьёз не присылает. Формат вне списка читается как «не
# картинка» (UnidentifiedImageError), как и любой другой мусор. MPO отдельной
# записи не имеет: его открывает JPEG и сам становится MPO. HEIF ради айфонов.
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "HEIF", "AVIF")

# Поворот ПО часовой стрелке (вправо) → соответствующий transpose в PIL.
_CW_TRANSPOSE = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def open_image(data: bytes) -> Image.Image:
    """Открыть изображение, отвергнув decompression bomb до декодирования.

    Собственный лимит Pillow мягкий: до 2×MAX_IMAGE_PIXELS он ограничивается
    предупреждением и декодирует картинку, а DecompressionBombError бросает
    только выше. Полагаться на это нельзя — 100 Мпикс это уже ~300 МБ RGB,
    и порог всё равно сработал бы после аллокации. Размер известен из
    заголовка, поэтому сверяем его сами и падаем до единого пикселя.

    Бросает Image.DecompressionBombError — вызывающий обязан превратить её в
    ошибку клиента (400), это некорректный ввод, а не сбой сервиса.
    """
    img = Image.open(io.BytesIO(data), formats=ALLOWED_FORMATS)
    width, height = img.size
    if width * height > MAX_IMAGE_PIXELS:
        img.close()
        raise Image.DecompressionBombError(
            f"Изображение {width}x{height} превышает лимит "
            f"{MAX_IMAGE_PIXELS} пикселей"
        )
    return img


def open_image_scaled(data: bytes, target: tuple[int, int]) -> tuple[Image.Image, bool]:
    """Открыть изображение под последующее уменьшение до target.

    Отличие от open_image: лимит проверяется по размеру ПОСЛЕ масштабного
    декодирования. JPEG умеет разжиматься сразу в 1/2, 1/4, 1/8 (Image.draft —
    это свойство DCT, а не отдельный ресайз), а результат мы всё равно ужимаем
    до target — значит полный битмап не нужен ни на секунду, и мерить надо то,
    что действительно займёт память.

    Защиту это не ослабляет, потому что бомба строится ровно на обратном.
    Мельче 1/8 draft не бывает: JPEG, заявляющий 65535x65535 (4.3 Гпикс), даёт
    8192x8192 = 67 Мпикс и упирается в лимит. А PNG/GIF/WebP — форматы, из
    которых бомбы и делают, потому что они жмут синтетику в тысячи раз, —
    масштабного декодирования не умеют вовсе, для них draft это no-op и
    проверка остаётся по полному размеру, как была. HEIC туда же: pillow-heif
    draft не реализует, то есть для айфонного снимка порог самый строгий.

    Возвращает (изображение, было_ли_масштабное_декодирование). Второй флаг
    обязателен: после draft img.size уже уменьшен, и вызывающий не должен
    принять это за «ресайз не нужен» и отдать исходные байты как есть — в
    хранилище уехал бы полноразмерный файл.
    """
    img = Image.open(io.BytesIO(data), formats=ALLOWED_FORMATS)
    source_size = img.size
    if target[0] > 0 and target[1] > 0:
        # mode=None: масштаб меняем, цветовой режим не трогаем — иначе
        # чёрно-белый JPEG молча приехал бы в RGB и потяжелел втрое.
        img.draft(None, target)
    width, height = img.size
    if width * height > MAX_IMAGE_PIXELS:
        img.close()
        raise Image.DecompressionBombError(
            f"Изображение {source_size[0]}x{source_size[1]} превышает лимит "
            f"{MAX_IMAGE_PIXELS} пикселей"
        )
    return img, img.size != source_size


def peek_extension(data: bytes) -> str | None:
    """Расширение результата обработки, не декодируя пиксели.

    Image.open читает только заголовок и уже знает format, а расширение зависит
    ровно от него — значит контент-адресный ключ можно собрать до запуска PIL и
    пропустить обработку целиком, если объект уже лежит в бакете. На переимпорте
    неизменившегося каталога это снимает почти всю работу с CPU.

    Формула обязана совпадать с ImageProcessor.process/process_with_thumbnail —
    разойдётся, и один файл ляжет в S3 под двумя разными ключами.
    None — формат не распознан; вызывающий идёт обычным путём через PIL.
    """
    try:
        with Image.open(io.BytesIO(data), formats=ALLOWED_FORMATS) as img:
            pil_format = img.format or "WEBP"
    except Exception:
        return None
    if pil_format in _JPEG_CONTAINERS:
        pil_format = "JPEG"
    ext = pil_format.lower()
    if ext == "jpeg":
        ext = "jpg"
    return f".{ext}"


def rotate_image(data: bytes, degrees: int) -> tuple[bytes, str]:
    """Повернуть изображение вправо на degrees (90/180/270 по часовой) без потерь.

    Для JPEG переиспользуются исходные таблицы квантования и сабсэмплинг
    (без переквантования). PNG/WebP поворот на кратные 90° — по природе без потерь.
    Возвращает (новые_байты, ext) где ext — расширение с точкой (".jpg"/".png"/".webp").
    Бросает ValueError при неверном угле.
    """
    if degrees not in _CW_TRANSPOSE:
        raise ValueError(f"Недопустимый угол поворота: {degrees}. Разрешены 90, 180, 270.")

    with open_image(data) as img:
        fmt = (img.format or "").upper()
        if fmt in _JPEG_CONTAINERS:  # см. ImageProcessor.process: MPO/HEIC → JPEG
            fmt = "JPEG"
        # Снимаем qtables/сабсэмплинг ДО трансформаций — transpose теряет эти атрибуты.
        qtables = getattr(img, "quantization", None) if fmt in ("JPEG", "JPG") else None
        try:
            sampling = get_sampling(img) if fmt in ("JPEG", "JPG") else -1
        except Exception:
            sampling = -1
        # Нормализуем EXIF-ориентацию в пиксели, затем поворачиваем.
        img = ImageOps.exif_transpose(img)
        rotated = img.transpose(_CW_TRANSPOSE[degrees])

        out = io.BytesIO()
        if fmt in ("JPEG", "JPG"):
            if rotated.mode in ("RGBA", "P"):
                rotated = rotated.convert("RGB")
            save_kwargs = {}
            if qtables:
                save_kwargs["qtables"] = qtables
                if sampling != -1:
                    save_kwargs["subsampling"] = sampling
            else:
                save_kwargs["quality"] = 95
            rotated.save(out, format="JPEG", **save_kwargs)
            return out.getvalue(), ".jpg"
        if fmt == "WEBP":
            rotated.save(out, format="WEBP", lossless=True)
            return out.getvalue(), ".webp"
        rotated.save(out, format="PNG")
        return out.getvalue(), ".png"


# Параметры превью. method — усилие кодировщика (0..6), а не качество: при том же
# quality более высокий method даёт файл меньше, платя временем кодирования.
# Замер на фото товаров (512px, q=82): 6 против дефолтной 4 — от −2% до −12%
# размера, PSNR в пределах 0.4 дБ (на глаз неотличимо), +15 мс на картинку.
# Ключи контент-адресные, каждая уникальная картинка кодируется один раз за всю
# жизнь, а отдаётся в ленту постоянно — дорогое кодирование здесь почти бесплатно.
_THUMB_QUALITY = 82
_THUMB_METHOD = 6


def make_thumbnail_webp(data: bytes, size: int) -> bytes:
    """Сделать WebP-превью из изображения (сторона не больше size)."""
    img = open_image(data)
    img = ImageOps.exif_transpose(img)
    img.thumbnail((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="WEBP", quality=_THUMB_QUALITY, method=_THUMB_METHOD)
    return buf.getvalue()


def _save_kwargs_for(fmt: str) -> dict:
    """Параметры пересохранения: не ронять JPEG/WebP до дефолтных 75/80.

    PNG lossless — качество не применимо. Вызывается при ресайзе/конверсии,
    когда исходные байты уже нельзя отдать as-is.
    """
    if fmt in ("JPEG", "JPG"):
        return {"optimize": True, "quality": 95}
    if fmt == "WEBP":
        return {"optimize": True, "quality": 95}
    return {"optimize": True}


@dataclass
class ProcessingParams:
    max_width: int
    max_height: int
    generate_thumbnail: bool
    thumbnail_size: int


class ImageProcessor:
    @staticmethod
    def process(data: bytes, params: ProcessingParams) -> tuple[bytes, str]:
        """
        Processes the image: resize if it exceeds max bounds.
        Returns (processed_bytes, file_extension).
        """
        img, drafted = open_image_scaled(data, (params.max_width, params.max_height))
        pil_format = img.format or "WEBP"
        # MPO is a JPEG-based multi-frame container (phones tag it on some camera
        # modes); HEIF/HEIC is what an iPhone shoots by default. Collapse both to a
        # plain JPEG so the stored file, its extension and the served content-type
        # are correct — never a bogus ".mpo"/".heic" nothing can display.
        is_jpeg_container = pil_format in _JPEG_CONTAINERS
        if is_jpeg_container:
            pil_format = "JPEG"
        orientation_applied = _has_non_default_orientation(img)
        if orientation_applied:
            img = ImageOps.exif_transpose(img)

        # Determine strict extension based on format
        ext = pil_format.lower()
        if ext == "jpeg":
            ext = "jpg"

        # Convert to RGB if it's saving as JPEG (cannot save RGBA as JPEG)
        converted_for_jpeg = pil_format == "JPEG" and img.mode in ("RGBA", "P")
        if converted_for_jpeg:
            img = img.convert("RGB")

        # drafted: картинка уже разжата в уменьшенном масштабе, исходные байты
        # ей больше не соответствуют — отдать их as-is значит залить оригинал.
        needs_resize = _needs_resize(img, params.max_width, params.max_height)
        if (not needs_resize and not converted_for_jpeg
                and not orientation_applied and not is_jpeg_container and not drafted):
            return data, f".{ext}"

        if params.max_width > 0 or params.max_height > 0:
            img = _resize_within(img, params.max_width, params.max_height)

        buf = io.BytesIO()
        img.save(buf, format=pil_format, **_save_kwargs_for(pil_format))
        return buf.getvalue(), f".{ext}"

    @staticmethod
    def process_with_thumbnail(data: bytes, params: ProcessingParams) -> tuple[bytes, str, bytes]:
        """
        Returns (main_bytes, main_ext, thumbnail_webp_bytes).
        """
        # First process main image
        img, drafted = open_image_scaled(data, (params.max_width, params.max_height))
        pil_format = img.format or "WEBP"
        # See process(): collapse MPO/HEIC containers to a plain JPEG.
        is_jpeg_container = pil_format in _JPEG_CONTAINERS
        if is_jpeg_container:
            pil_format = "JPEG"
        orientation_applied = _has_non_default_orientation(img)
        if orientation_applied:
            img = ImageOps.exif_transpose(img)

        ext = pil_format.lower()
        if ext == "jpeg":
            ext = "jpg"

        converted_for_jpeg = pil_format == "JPEG" and img.mode in ("RGBA", "P")
        if converted_for_jpeg:
            img = img.convert("RGB")

        needs_resize = _needs_resize(img, params.max_width, params.max_height)
        if needs_resize:
            main_img = _resize_within(img, params.max_width, params.max_height)
        else:
            main_img = img

        if (needs_resize or converted_for_jpeg or orientation_applied
                or is_jpeg_container or drafted):
            main_buf = io.BytesIO()
            main_img.save(main_buf, format=pil_format, **_save_kwargs_for(pil_format))
            main_bytes = main_buf.getvalue()
        else:
            main_bytes = data

        # Then generate WebP thumbnail
        thumb_img = main_img.copy()
        size = params.thumbnail_size or 200
        thumb_img.thumbnail((size, size), Image.LANCZOS)
        
        # WebP fully supports transparency (RGBA/P)
        thumb_buf = io.BytesIO()
        thumb_img.save(thumb_buf, format="WEBP",
                       quality=_THUMB_QUALITY, method=_THUMB_METHOD)
        thumb_bytes = thumb_buf.getvalue()

        return main_bytes, f".{ext}", thumb_bytes


def _has_non_default_orientation(img: Image.Image) -> bool:
    try:
        return img.getexif().get(274, 1) not in (1, None)
    except Exception:
        return False


def _needs_resize(img: Image.Image, max_w: int, max_h: int) -> bool:
    w, h = img.size
    if max_w <= 0:
        max_w = w
    if max_h <= 0:
        max_h = h
    return w > max_w or h > max_h


def _resize_within(img: Image.Image, max_w: int, max_h: int) -> Image.Image:
    w, h = img.size
    if max_w <= 0:
        max_w = w
    if max_h <= 0:
        max_h = h
    if w <= max_w and h <= max_h:
        return img
    ratio = min(max_w / w, max_h / h)
    new_w = int(w * ratio)
    new_h = int(h * ratio)
    return img.resize((new_w, new_h), Image.LANCZOS)
