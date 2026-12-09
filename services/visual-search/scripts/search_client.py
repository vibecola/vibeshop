"""CLI-клиент фото-поиска: шлёт фото в api-server и печатает похожие товары.

Дёргает публичный эндпоинт `POST /api/visual/search` (multipart: file + опц.
company_id + query k) и по умолчанию подтягивает название каждого товара через
`GET /api/products/{id}`. Векторы/эмбеддинги тут не считаются — вся ML-часть на
сервисе visual-search за спиной api-server.

  # локально (uv)
  PYTHONUTF8=1 uv run python scripts/search_client.py photo.jpg
  uv run python scripts/search_client.py photo.jpg --k 20 --company-id 42
  uv run python scripts/search_client.py photo.jpg --api http://127.0.0.1:8000 --json

  # с рамкой предмета (X Y W H в долях 0..1 исходного фото) — фон исключается
  uv run python scripts/search_client.py photo.jpg --crop 0.1 0.09 0.33 0.44

  # в контейнере (без uv)
  python -m scripts.search_client photo.jpg
"""
import argparse
import mimetypes
import sys
from pathlib import Path

import httpx

DEFAULT_API = "http://127.0.0.1:8000"
_ALLOWED = {"image/jpeg", "image/png", "image/webp"}


def _guess_content_type(path: Path) -> str:
    ctype, _ = mimetypes.guess_type(path.name)
    return ctype if ctype in _ALLOWED else "image/jpeg"


def search(
    api: str,
    image: Path,
    k: int,
    company_id: int | None,
    crop: tuple[float, float, float, float] | None = None,
) -> list[dict]:
    """POST /api/visual/search -> список {product_id, distance} по убыванию похожести.

    crop=(x, y, w, h) — рамка предмета в долях 0..1 исходного фото; api-server обрежет
    фото по ней до эмбеддинга, исключив фон.
    """
    data: dict[str, str] = {}
    if company_id is not None:
        data["company_id"] = str(company_id)
    if crop is not None:
        x, y, w, h = crop
        data.update(crop_x=str(x), crop_y=str(y), crop_w=str(w), crop_h=str(h))
    with image.open("rb") as fh:
        files = {"file": (image.name, fh, _guess_content_type(image))}
        resp = httpx.post(
            f"{api}/api/visual/search",
            params={"k": k},
            data=data,
            files=files,
            timeout=60,
        )
    resp.raise_for_status()
    return resp.json()["results"]


def fetch_name(api: str, product_id: int) -> str:
    """GET /api/products/{id} -> название товара (пусто, если недоступен)."""
    try:
        resp = httpx.get(f"{api}/api/products/{product_id}", timeout=15)
        resp.raise_for_status()
        return resp.json().get("name", "") or ""
    except httpx.HTTPError:
        return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="Фото-поиск похожих товаров через api-server.")
    ap.add_argument("image", type=Path, help="Путь к фото-запросу (JPEG/PNG/WebP)")
    ap.add_argument("--api", default=DEFAULT_API, help=f"База api-server (по умолч. {DEFAULT_API})")
    ap.add_argument("--k", type=int, default=12, help="Сколько товаров вернуть (1..50)")
    ap.add_argument("--company-id", type=int, default=None, help="Скоуп на одну компанию; по умолч. — по всем")
    ap.add_argument(
        "--crop", type=float, nargs=4, metavar=("X", "Y", "W", "H"), default=None,
        help="Рамка предмета в долях 0..1 (левый-верх X Y + ширина/высота); фон исключается",
    )
    ap.add_argument("--no-details", action="store_true", help="Не тянуть названия (только id + distance)")
    ap.add_argument("--json", action="store_true", help="Печатать сырой JSON-ответ")
    args = ap.parse_args()

    if not args.image.is_file():
        print(f"Файл не найден: {args.image}", file=sys.stderr)
        return 2

    crop = tuple(args.crop) if args.crop else None
    try:
        results = search(args.api, args.image, args.k, args.company_id, crop)
    except httpx.HTTPStatusError as e:
        print(f"Ошибка {e.response.status_code}: {e.response.text}", file=sys.stderr)
        return 1
    except httpx.HTTPError as e:
        print(f"Сеть/подключение к {args.api}: {e}", file=sys.stderr)
        return 1

    if args.json:
        import json

        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0

    scope = "всем каталогом" if args.company_id is None else f"компанией {args.company_id}"
    if crop:
        scope += f", рамка {tuple(crop)}"
    if not results:
        print(f"Похожих товаров не найдено (поиск по {scope}).")
        return 0

    print(f"Топ-{len(results)} похожих (поиск по {scope}):")
    for i, r in enumerate(results, 1):
        pid, dist = r["product_id"], r["distance"]
        name = "" if args.no_details else fetch_name(args.api, pid)
        suffix = f"  {name}" if name else ""
        # distance = косинус-дистанция (0 = идентично); similarity = 1 - distance
        print(f"{i:>2}. product_id={pid:<8} distance={dist:.4f} (sim={1 - dist:.3f}){suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
