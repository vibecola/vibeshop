import io

from PIL import Image

from app.utils.images import normalize_orientation, render_placement_markers


def _jpeg_bytes(w=100, h=60, color=(10, 20, 30), exif_orientation=None) -> bytes:
    img = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    if exif_orientation is not None:
        exif = img.getexif()
        exif[0x0112] = exif_orientation  # тег Orientation
        img.save(buf, format="JPEG", exif=exif)
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


def test_normalize_orientation_rotates_and_strips_exif():
    # Orientation=6 → поворот на 90°, итог: ширина/высота меняются местами.
    raw = _jpeg_bytes(w=100, h=60, exif_orientation=6)
    out = normalize_orientation(raw)
    img = Image.open(io.BytesIO(out))
    assert img.size == (60, 100)
    assert img.getexif().get(0x0112) in (None, 1)


def test_normalize_orientation_noop_keeps_dimensions():
    raw = _jpeg_bytes(w=100, h=60)
    out = normalize_orientation(raw)
    img = Image.open(io.BytesIO(out))
    assert img.size == (100, 60)


def test_render_placement_markers_keeps_size_and_returns_image():
    raw = _jpeg_bytes(w=200, h=120)
    boxes = [(0.1, 0.1, 0.3, 0.3), (0.5, 0.5, 0.4, 0.4)]
    out = render_placement_markers(raw, boxes)
    img = Image.open(io.BytesIO(out))
    assert img.size == (200, 120)


def test_render_placement_markers_changes_pixels():
    raw = _jpeg_bytes(w=200, h=120, color=(0, 0, 0))
    out = render_placement_markers(raw, [(0.1, 0.1, 0.5, 0.5)])
    assert out != raw  # рамка нарисована → байты изменились
