import io

import pytest
from PIL import Image, UnidentifiedImageError

from app.utils import image_processing
from app.utils.image_processing import (
    ImageProcessor,
    ProcessingParams,
    make_thumbnail_webp,
    open_image,
    rotate_image,
)


def _png_bytes(w=500, h=300, color=(10, 20, 30)):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="PNG")
    return buf.getvalue()


def test_thumbnail_is_webp_and_bounded():
    thumb = make_thumbnail_webp(_png_bytes(1000, 800), 200)
    img = Image.open(io.BytesIO(thumb))
    assert img.format == "WEBP"
    assert max(img.size) <= 200


def test_process_resizes_within_bounds():
    data = _png_bytes(2000, 2000)
    out, ext = ImageProcessor.process(
        data, ProcessingParams(max_width=800, max_height=800,
                               generate_thumbnail=False, thumbnail_size=200))
    img = Image.open(io.BytesIO(out))
    assert max(img.size) <= 800
    assert ext == ".png"


def test_process_with_thumbnail_returns_three():
    data = _png_bytes(1200, 900)
    main, ext, thumb = ImageProcessor.process_with_thumbnail(
        data, ProcessingParams(max_width=1000, max_height=1000,
                               generate_thumbnail=True, thumbnail_size=200))
    assert ext == ".png"
    assert Image.open(io.BytesIO(thumb)).format == "WEBP"


def test_rotate_90_swaps_dimensions():
    data = _png_bytes(400, 200)
    out, ext = rotate_image(data, 90)
    assert Image.open(io.BytesIO(out)).size == (200, 400)
    assert ext == ".png"


def test_pillow_global_limit_is_armed():
    """Лимит Pillow выставлен из модуля — страховка на путях мимо open_image.

    Равным MAX_IMAGE_PIXELS он быть не может: Pillow меряет заголовок и бьёт до
    масштабного декодирования. Потолок — худший случай нашего же лимита, столько
    пикселей в заголовке допустимо у файла, который в 1/8 ещё уложится в память.
    """
    assert Image.MAX_IMAGE_PIXELS == (
        image_processing.MAX_IMAGE_PIXELS * image_processing._MAX_DRAFT_SCALE**2
    )


def _jpeg_bytes(w, h, mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, (w, h), "white" if mode != "L" else 255).save(
        buf, format="JPEG", quality=20)
    return buf.getvalue()


def test_large_jpeg_passes_via_scaled_decoding():
    """Легальный крупный снимок не бомба: в память он ложится уменьшенным.

    7087x7087 — квадратный студийный кадр поставщика, 50.2 Мпикс. По заголовку
    он выше лимита, по памяти после draft — втрое ниже.
    """
    data = _jpeg_bytes(7087, 7087)
    img, drafted = image_processing.open_image_scaled(data, (2000, 2000))
    with img:
        assert drafted
        assert img.size[0] * img.size[1] <= image_processing.MAX_IMAGE_PIXELS
    out, ext = ImageProcessor.process(data, ProcessingParams(2000, 2000, False, 512))
    assert ext == ".jpg"
    assert max(Image.open(io.BytesIO(out)).size) == 2000


def test_drafted_jpeg_is_never_returned_as_source_bytes():
    """После draft исходные байты картинке не соответствуют — отдать их нельзя.

    Ловит регрессию, при которой уменьшенный img проходит проверку «ресайз не
    нужен» и в хранилище уезжает полноразмерный оригинал.
    """
    data = _jpeg_bytes(9000, 9000)
    out, _ = ImageProcessor.process(data, ProcessingParams(2000, 2000, False, 512))
    assert out is not data
    assert max(Image.open(io.BytesIO(out)).size) == 2000


def test_png_bomb_still_rejected():
    """PNG масштабного декодирования не умеет — проверка по полному размеру.

    Это и есть профиль бомбы: 625 Мпикс из пары мегабайт синтетики.
    """
    data = _png_bytes(25000, 25000)
    assert len(data) < 5 * 1024 * 1024
    with pytest.raises(Image.DecompressionBombError):
        image_processing.open_image_scaled(data, (2000, 2000))


def test_scaled_decoding_keeps_colour_mode():
    """draft(None, ...) меняет масштаб, но не режим: серый JPEG не станет RGB."""
    img, drafted = image_processing.open_image_scaled(_jpeg_bytes(9000, 9000, "L"),
                                                      (2000, 2000))
    with img:
        assert drafted
        assert img.mode == "L"


@pytest.mark.parametrize("call", [
    lambda data: open_image(data),
    lambda data: make_thumbnail_webp(data, 200),
    lambda data: rotate_image(data, 90),
    lambda data: ImageProcessor.process(
        data, ProcessingParams(800, 800, False, 200)),
    lambda data: ImageProcessor.process_with_thumbnail(
        data, ProcessingParams(800, 800, True, 200)),
])
def test_oversized_image_rejected_before_decoding(monkeypatch, call):
    """Все точки декодирования отвергают bomb по заголовку, не аллоцируя битмап.

    Лимит подменяем вместо генерации реальных 50 Мпикс: проверяется механизм,
    а не конкретное число. Настоящий лимит зафиксирован тестом выше.
    """
    monkeypatch.setattr(image_processing, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(Image.DecompressionBombError):
        call(_png_bytes(500, 300))


def test_image_within_limit_still_opens(monkeypatch):
    monkeypatch.setattr(image_processing, "MAX_IMAGE_PIXELS", 500 * 300)
    with open_image(_png_bytes(500, 300)) as img:
        assert img.size == (500, 300)


# --- HEIC/HEIF: айфон снимает в нём по умолчанию ---

def _heic_bytes(w=800, h=600, color=(200, 60, 40)):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="HEIF")
    return buf.getvalue()


def test_heic_opens_at_all():
    """register_heif_opener на уровне модуля: без него тут был бы UnidentifiedImageError."""
    with open_image(_heic_bytes()) as img:
        assert img.format in ("HEIF", "HEIC")
        assert img.size == (800, 600)


def test_heic_is_stored_as_jpeg():
    """.heic в публичном бакете не покажет ни браузер, ни почтовый клиент."""
    out, ext = ImageProcessor.process(
        _heic_bytes(), ProcessingParams(max_width=2000, max_height=2000,
                                        generate_thumbnail=False, thumbnail_size=512))
    assert ext == ".jpg"
    assert Image.open(io.BytesIO(out)).format == "JPEG"


def test_heic_is_never_returned_as_source_bytes():
    """Даже когда ресайз не нужен: исходные байты — это HEIC, а ключ уже .jpg."""
    data = _heic_bytes(100, 100)
    out, ext = ImageProcessor.process(
        data, ProcessingParams(max_width=2000, max_height=2000,
                               generate_thumbnail=False, thumbnail_size=512))
    assert out != data
    assert ext == ".jpg"


def test_heic_key_extension_matches_processing():
    """peek_extension считает ключ до PIL — разойдётся, и файл ляжет под двумя ключами."""
    data = _heic_bytes()
    _, ext = ImageProcessor.process(
        data, ProcessingParams(max_width=2000, max_height=2000,
                               generate_thumbnail=False, thumbnail_size=512))
    assert image_processing.peek_extension(data) == ext


def test_heic_thumbnail_is_webp():
    main, ext, thumb = ImageProcessor.process_with_thumbnail(
        _heic_bytes(1200, 900), ProcessingParams(max_width=1000, max_height=1000,
                                                 generate_thumbnail=True, thumbnail_size=512))
    assert ext == ".jpg"
    assert Image.open(io.BytesIO(main)).format == "JPEG"
    assert Image.open(io.BytesIO(thumb)).format == "WEBP"


def test_rotating_heic_yields_jpeg():
    out, ext = rotate_image(_heic_bytes(800, 600), 90)
    assert ext == ".jpg"
    img = Image.open(io.BytesIO(out))
    assert img.format == "JPEG"
    assert img.size == (600, 800)


def _multi_frame_jpeg() -> bytes:
    """Два кадра в одном файле: так снимают телефоны в режиме серии и портрета."""
    frames = [Image.new("RGB", (32, 32), color) for color in ("red", "blue")]
    out = io.BytesIO()
    frames[0].save(out, format="MPO", save_all=True, append_images=frames[1:])
    return out.getvalue()


def test_mpo_opens_through_the_jpeg_entry():
    assert image_processing.open_image(_multi_frame_jpeg()).format == "MPO"
    assert image_processing.peek_extension(_multi_frame_jpeg()) == ".jpg"


@pytest.mark.parametrize("fmt", ["TIFF", "BMP", "EPS", "PDF"])
def test_formats_outside_the_list_are_not_images(fmt):
    out = io.BytesIO()
    Image.new("RGB", (32, 32), "red").save(out, format=fmt)
    data = out.getvalue()
    with pytest.raises(UnidentifiedImageError):
        image_processing.open_image(data)
    with pytest.raises(UnidentifiedImageError):
        image_processing.open_image_scaled(data, (16, 16))
    assert image_processing.peek_extension(data) is None


def test_avif_from_suppliers_is_accepted():
    """На проде 97 таких фото: часть поставщиков отдаёт каталог в AVIF."""
    out = io.BytesIO()
    Image.new("RGB", (32, 32), "red").save(out, format="AVIF")
    data = out.getvalue()
    assert image_processing.open_image(data).format == "AVIF"
    assert image_processing.peek_extension(data) == ".avif"
