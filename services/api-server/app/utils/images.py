"""Обработка изображений: EXIF-нормализация и отрисовка рамок для примерки."""
import io

from PIL import Image, ImageDraw, ImageFont, ImageOps
from PIL.JpegImagePlugin import get_sampling

from app.utils.image_processing import ALLOWED_FORMATS

# Цвет и геометрия рамок-подсказок для tryon.
_MARKER_COLOR = (255, 0, 90)
_MARKER_OUTLINE_WIDTH_FRAC = 0.006  # доля от min(ширина, высота)
_MIN_OUTLINE_WIDTH = 2


def _detect_format(img: Image.Image) -> str:
    """Возвращает формат для повторного сохранения; по умолчанию JPEG."""
    fmt = (img.format or "JPEG").upper()
    return "JPEG" if fmt == "MPO" else fmt


def normalize_orientation(file_bytes: bytes) -> bytes:
    """Запекает поворот по EXIF в пиксели и удаляет EXIF.

    Решает проблему «фото набок»: телефоны пишут ориентацию в EXIF, а не
    поворачивают пиксели. Возвращает байты в исходном формате без EXIF-тегов.
    """
    with Image.open(io.BytesIO(file_bytes), formats=ALLOWED_FORMATS) as img:
        fmt = _detect_format(img)
        # Снимаем таблицы квантования/сабсэмплинг ДО transpose — он их теряет.
        # Иначе пересохранение JPEG упало бы до дефолтного quality=75.
        qtables = getattr(img, "quantization", None) if fmt == "JPEG" else None
        try:
            sampling = get_sampling(img) if fmt == "JPEG" else -1
        except Exception:
            sampling = -1
        transposed = ImageOps.exif_transpose(img)
        converted = transposed.mode in ("P", "RGBA") and fmt == "JPEG"
        if converted:
            transposed = transposed.convert("RGB")
        out = io.BytesIO()
        save_kwargs: dict = {}
        if fmt == "JPEG":
            # Переиспользуем исходные таблицы квантования — переквантования нет.
            # После convert число компонент меняется, таблицы не подходят — берём q=95.
            if qtables and not converted:
                save_kwargs["qtables"] = qtables
                if sampling != -1:
                    save_kwargs["subsampling"] = sampling
            else:
                save_kwargs["quality"] = 95
        # save без exif= → EXIF не переносится.
        transposed.save(out, format=fmt, **save_kwargs)
        return out.getvalue()


def render_placement_markers(
    file_bytes: bytes,
    boxes: list[tuple[float, float, float, float]],
) -> bytes:
    """Рисует пронумерованные рамки по нормализованным (0..1) боксам.

    boxes — список (x, y, w, h) в том же порядке, в каком товары пойдут в ИИ;
    номер рамки = индекс + 1. Картинка возвращается того же размера и формата.
    """
    with Image.open(io.BytesIO(file_bytes), formats=ALLOWED_FORMATS) as img:
        fmt = _detect_format(img)
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        canvas = img.copy()
        draw = ImageDraw.Draw(canvas)
        width, height = canvas.size
        line_w = max(_MIN_OUTLINE_WIDTH, round(min(width, height) * _MARKER_OUTLINE_WIDTH_FRAC))
        font_size = max(12, round(min(width, height) * 0.05))
        try:
            font = ImageFont.load_default(size=font_size)
        except TypeError:  # старый Pillow без size=
            font = ImageFont.load_default()

        for idx, (x, y, w, h) in enumerate(boxes, start=1):
            left = round(x * width)
            top = round(y * height)
            right = round((x + w) * width)
            bottom = round((y + h) * height)
            draw.rectangle([left, top, right, bottom], outline=_MARKER_COLOR, width=line_w)
            label = str(idx)
            pad = line_w + 2
            tx = left + pad
            ty = top + pad
            bbox = draw.textbbox((tx, ty), label, font=font)
            draw.rectangle(bbox, fill=_MARKER_COLOR)
            draw.text((tx, ty), label, fill=(255, 255, 255), font=font)

        out = io.BytesIO()
        if fmt == "JPEG" and canvas.mode == "RGBA":
            canvas = canvas.convert("RGB")
        canvas.save(out, format=fmt)
        return out.getvalue()
