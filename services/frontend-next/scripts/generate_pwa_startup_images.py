"""Generate static iOS launch screens matching the HTML PWA splash.

Run with the bundled workspace Python (Pillow is required). The generated PNGs
are committed because Safari reads them before any application code can run.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont


ROOT = Path(__file__).resolve().parents[1]
LEGACY_STATIC = ROOT.parent / "frontend" / "static"
OUTPUT = ROOT / "src" / "images" / "pwa"

# (pixel width, pixel height, device pixel ratio)
SIZES = (
    (1290, 2796, 3),  # iPhone 16 Pro Max / 15 Pro Max
    (1206, 2622, 3),  # iPhone 16 Pro
    (1179, 2556, 3),  # iPhone 15 Pro / 15 / 14 Pro
    (1284, 2778, 3),  # iPhone 14 Plus / 13 Pro Max
    (1170, 2532, 3),  # iPhone 14 / 13 / 12
    (1242, 2688, 3),  # iPhone 11 Pro Max / XS Max
    (828, 1792, 2),   # iPhone 11 / XR
    (1125, 2436, 3),  # iPhone 11 Pro / X / XS
    (1242, 2208, 3),  # iPhone 8 Plus
    (750, 1334, 2),   # iPhone SE 2/3 / 8
    (640, 1136, 2),   # iPhone SE 1
    (2048, 2732, 2),  # iPad Pro 12.9
    (1668, 2388, 2),  # iPad Pro 11
    (1640, 2360, 2),  # iPad Air 10.9
    (1668, 2224, 2),  # iPad Pro 10.5
    (1536, 2048, 2),  # iPad 9.7 / Mini
)

# Те же цвета и та же геометрия, что у CSS-заставки в public/pwa/start.html:
# `radial-gradient(78% 34% at 50% 44%, #45a449 0%, #2f7d32 100%)`. Совпадать
# они обязаны: эту картинку iOS показывает первой, а через мгновение её
# сменяет HTML-заставка, и разошедшийся край виден как скачок цвета.
#
# Тёмного края (#256827) здесь больше нет намеренно. Он ложился дугой на
# нижнюю часть экрана, и область под home indicator выглядела полосой чужого
# оттенка. Теперь свечение гаснет до #2f7d32 раньше безопасных зон, а
# #2f7d32 — это и фон <html>, и theme-color, и background_color манифеста.
STOPS = (
    (0.0, (69, 164, 73)),
    (1.0, (47, 125, 50)),
)


def interpolate_color(position: float) -> tuple[int, int, int]:
    position = max(0.0, min(1.0, position))
    for index in range(len(STOPS) - 1):
        start_pos, start = STOPS[index]
        end_pos, end = STOPS[index + 1]
        if position <= end_pos:
            amount = (position - start_pos) / (end_pos - start_pos)
            return tuple(round(a + (b - a) * amount) for a, b in zip(start, end))
    return STOPS[-1][1]


def gradient(width: int, height: int) -> Image.Image:
    small_width = min(width, 430)
    small_height = max(1, round(height * small_width / width))
    image = Image.new("RGB", (small_width, small_height))
    pixels = image.load()

    center_x = small_width * 0.5
    center_y = small_height * 0.44
    radius_x = small_width * 0.78
    radius_y = small_height * 0.34
    for y in range(small_height):
        for x in range(small_width):
            distance = math.sqrt(
                ((x - center_x) / radius_x) ** 2
                + ((y - center_y) / radius_y) ** 2
            )
            pixels[x, y] = interpolate_color(distance)

    return image.resize((width, height), Image.Resampling.BICUBIC)


def generate(width: int, height: int, dpr: int, logo: Image.Image, font_path: Path) -> None:
    canvas = gradient(width, height).convert("RGBA")
    logo_size = min(188 * dpr, round(width * 0.48))
    logo_scaled = logo.resize((logo_size, logo_size), Image.Resampling.LANCZOS)

    group_height = logo_size + 30 * dpr + 42 * dpr
    logo_x = (width - logo_size) // 2
    logo_y = round((height - group_height) * 0.46)

    shadow_padding = 28 * dpr
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    radius = 44 * dpr
    shadow_draw.rounded_rectangle(
        (
            logo_x,
            logo_y + 10 * dpr,
            logo_x + logo_size,
            logo_y + logo_size + 10 * dpr,
        ),
        radius=radius,
        fill=(0, 0, 0, 105),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(shadow_padding))
    canvas.alpha_composite(shadow)
    canvas.alpha_composite(logo_scaled, (logo_x, logo_y))

    font = ImageFont.truetype(str(font_path), 32 * dpr)
    draw = ImageDraw.Draw(canvas)
    text = "Благоустрой"
    bounds = draw.textbbox((0, 0), text, font=font)
    text_width = bounds[2] - bounds[0]
    text_y = logo_y + logo_size + 30 * dpr
    draw.text(((width - text_width) / 2, text_y), text, font=font, fill="white")

    OUTPUT.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(
        OUTPUT / f"apple-splash-{width}x{height}.png",
        format="PNG",
        optimize=True,
    )


def first_existing(*candidates: Path) -> Path:
    """Первый существующий путь — иначе внятная ошибка вместо трассировки Pillow.

    Логотип живёт здесь же, в `public/pwa/`: половина на FastAPI его уже
    отдала. Шрифт всё ещё лежит в её статике — своего у этого сервиса нет, а
    тянуть шрифт в репозиторий ради офлайн-генератора незачем.
    """
    for candidate in candidates:
        if candidate.exists():
            return candidate
    names = ", ".join(str(candidate) for candidate in candidates)
    raise SystemExit(f"не найден ни один из файлов: {names}")


def main() -> None:
    logo = Image.open(
        first_existing(
            ROOT / "public" / "pwa" / "splash-logo.png",
            LEGACY_STATIC / "splash-logo.png",
        )
    ).convert("RGBA")
    font_path = first_existing(LEGACY_STATIC / "fonts" / "PTSansCaption-Bold.ttf")
    for width, height, dpr in SIZES:
        generate(width, height, dpr, logo, font_path)


if __name__ == "__main__":
    main()
