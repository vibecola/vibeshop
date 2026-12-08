"""
Заливка сборочных интерьеров «Благоустрой» через админское API.

Читает интерьеры/interiors.json (40 интерьеров: по 10 товаров и 3 фото),
на каждый интерьер делает:

    POST   /api/admin/projects              — черновик с товарами
    POST   /api/admin/projects/{id}/images  — по одному фото (multipart)
    PATCH  /api/admin/projects/{id}         — is_published=true (с --publish)

Порядок именно такой: карточка публикуется уже с фотографиями, а не пустой.

Идемпотентность — через стейт-файл (по умолчанию рядом с JSON,
`.import_state.json`): уже созданные проекты и загруженные фото повторно
не заливаются, поэтому прерванный запуск можно просто повторить.

Авторизация: X-Service-Token (по умолчанию читается из secrets/service_token.txt)
либо cookie админской сессии через --cookie. Сервисный токен через интернет не
принимается (NEC-577): с ним на прод — только ssh-туннелем к api-server,
`--base-url http://127.0.0.1:18000` при `ssh -L 18000:127.0.0.1:8000`.

Примеры:
    uv run python -m scripts.import_interiors --only interior_01 --dry-run
    uv run python -m scripts.import_interiors --only interior_01 --publish
    uv run python -m scripts.import_interiors --publish            # все 40
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA = PROJECT_ROOT / "интерьеры" / "interiors.json"
DEFAULT_OVERRIDES = PROJECT_ROOT / "интерьеры" / "overrides.json"
DEFAULT_SECRET = PROJECT_ROOT.parent.parent / "secrets" / "service_token.txt"

AUTHOR_NAME = "Благоустрой"
PROJECT_TYPE = "design_project"
CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
MAX_IMAGE_BYTES = 20 * 1024 * 1024

_MISSING_RE = re.compile(r"Товары с ID не найдены:\s*\[([0-9,\s]*)\]")


def log(message: str) -> None:
    print(message, flush=True)


def resolve_meta(interior: dict, overrides: dict, forced_name: str | None) -> tuple[str, str | None]:
    """Название и описание: файл overrides главнее JSON-заготовки, --name главнее всего."""
    override = overrides.get(interior["id"], {})
    name = forced_name or (override.get("name") or "").strip() or interior["style"] or interior["title"]
    description = (override.get("description") or "").strip() or None
    return name, description


class State:
    """Что уже создано на проде — чтобы повтор запуска ничего не дублировал."""

    def __init__(self, path: Path):
        self.path = path
        self.data: dict = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def get(self, interior_id: str) -> dict:
        return self.data.setdefault(
            interior_id, {"project_id": None, "images": [], "published": False}
        )

    def save(self) -> None:
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")


class AdminApi:
    def __init__(self, base_url: str, token: str | None, cookie: str | None, timeout: float):
        headers = {}
        if token:
            headers["X-Service-Token"] = token
        if cookie:
            headers["Cookie"] = cookie
        self.client = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout)

    def close(self) -> None:
        self.client.close()

    def _check(self, response: httpx.Response) -> httpx.Response:
        if response.status_code >= 400:
            raise RuntimeError(
                f"{response.request.method} {response.request.url} → "
                f"{response.status_code}: {response.text[:500]}"
            )
        return response

    def create_project(self, payload: dict) -> dict:
        return self._check(self.client.post("/api/admin/projects", json=payload)).json()

    def upload_image(self, project_id: int, path: Path) -> dict:
        content_type = CONTENT_TYPES[path.suffix.lower()]
        with path.open("rb") as handle:
            files = {"file": (path.name, handle, content_type)}
            response = self.client.post(f"/api/admin/projects/{project_id}/images", files=files)
        return self._check(response).json()

    def patch_project(self, project_id: int, payload: dict) -> dict:
        return self._check(self.client.patch(f"/api/admin/projects/{project_id}", json=payload)).json()


def import_interior(
    api: AdminApi, interior: dict, images_root: Path, state: State, overrides: dict, args
) -> None:
    interior_id = interior["id"]
    entry = state.get(interior_id)
    product_ids = [int(p["id"]) for p in interior["products"]]
    photos = [images_root / photo["file"] for photo in interior["photos"]]

    for photo in photos:
        if not photo.exists():
            raise FileNotFoundError(f"{interior_id}: нет файла {photo}")
        if photo.suffix.lower() not in CONTENT_TYPES:
            raise ValueError(f"{interior_id}: неподдерживаемый формат {photo.name}")
        if photo.stat().st_size > MAX_IMAGE_BYTES:
            raise ValueError(f"{interior_id}: {photo.name} больше 20 МБ")

    name, description = resolve_meta(interior, overrides, args.name)
    payload = {
        "name": name,
        "description": description,
        "type": PROJECT_TYPE,
        "is_active": True,
        "is_published": False,  # публикуем после загрузки фото
        "author_name": AUTHOR_NAME,
        "is_idea": True,
        "technologies": [],
        "product_ids": product_ids,
    }

    if args.dry_run:
        log(f"[dry-run] {interior_id}: «{name}», товаров {len(product_ids)}, фото {len(photos)}")
        return

    if entry["project_id"] is None:
        try:
            project = api.create_project(payload)
        except RuntimeError as error:
            missing = _MISSING_RE.search(str(error))
            if not (missing and args.drop_missing):
                raise
            gone = {int(x) for x in missing.group(1).replace(" ", "").split(",") if x}
            payload["product_ids"] = [pid for pid in product_ids if pid not in gone]
            log(f"  ! {interior_id}: товаров нет на проде, пропускаю {sorted(gone)}")
            if not payload["product_ids"]:
                raise RuntimeError(f"{interior_id}: на проде не осталось ни одного товара") from error
            project = api.create_project(payload)
        entry["project_id"] = project["id"]
        state.save()
        log(f"  + {interior_id}: проект {project['id']} создан, товаров {len(payload['product_ids'])}")
    else:
        log(f"  = {interior_id}: проект {entry['project_id']} уже создан, пропускаю создание")
        if args.sync_meta:
            api.patch_project(entry["project_id"], {"name": name, "description": description})
            log(f"  ~ {interior_id}: название и описание обновлены («{name}»)")

    project_id = entry["project_id"]
    for photo in photos:
        if photo.name in entry["images"]:
            log(f"    = {photo.name} уже загружено")
            continue
        image = api.upload_image(project_id, photo)
        entry["images"].append(photo.name)
        state.save()
        log(f"    + {photo.name} → image_id={image['id']}")

    if args.publish and not entry["published"]:
        api.patch_project(project_id, {"is_published": True})
        entry["published"] = True
        state.save()
        log(f"  + {interior_id}: опубликован")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="Залить сборочные интерьеры «Благоустрой» через админское API"
    )
    parser.add_argument("--base-url", default="https://erablaga.ru", help="База API (по умолчанию прод)")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument(
        "--overrides",
        type=Path,
        default=DEFAULT_OVERRIDES,
        help="JSON с названиями и описаниями по id интерьера",
    )
    parser.add_argument(
        "--images-root",
        type=Path,
        default=None,
        help="Куда резолвить пути photos[].file (по умолчанию папка JSON)",
    )
    parser.add_argument("--state-file", type=Path, default=None)
    parser.add_argument(
        "--service-token", default=None, help="X-Service-Token; по умолчанию secrets/service_token.txt"
    )
    parser.add_argument("--cookie", default=None, help="Cookie админской сессии вместо сервисного токена")
    parser.add_argument("--only", default=None, help="Список id интерьеров через запятую (interior_01,interior_02)")
    parser.add_argument("--limit", type=int, default=None, help="Взять только первые N интерьеров")
    parser.add_argument("--name", default=None, help="Переопределить название (только вместе с --only)")
    parser.add_argument("--publish", action="store_true", help="Опубликовать после загрузки фото")
    parser.add_argument(
        "--sync-meta",
        action="store_true",
        help="Уже созданным проектам переписать название и описание из overrides",
    )
    parser.add_argument(
        "--drop-missing", action="store_true", help="Если товара нет на проде — создать интерьер без него"
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()

    data = json.loads(args.data.read_text(encoding="utf-8"))
    interiors = data["interiors"]
    if args.only:
        wanted = [x.strip() for x in args.only.split(",") if x.strip()]
        by_id = {item["id"]: item for item in interiors}
        unknown = [x for x in wanted if x not in by_id]
        if unknown:
            parser.error(f"нет таких интерьеров в JSON: {unknown}")
        interiors = [by_id[x] for x in wanted]
    if args.limit:
        interiors = interiors[: args.limit]
    if args.name and len(interiors) != 1:
        parser.error("--name работает только для одного интерьера")

    overrides: dict = {}
    if args.overrides and args.overrides.exists():
        raw = json.loads(args.overrides.read_text(encoding="utf-8"))
        overrides = {k: v for k, v in raw.items() if not k.startswith("_")}

    images_root = args.images_root or args.data.parent
    state = State(args.state_file or args.data.parent / ".import_state.json")

    token = args.service_token
    if not token and not args.cookie:
        if not DEFAULT_SECRET.exists():
            parser.error(f"не найден {DEFAULT_SECRET}; передай --service-token или --cookie")
        token = DEFAULT_SECRET.read_text(encoding="utf-8").strip()

    log(
        f"{args.base_url} | интерьеров к заливке: {len(interiors)} | "
        f"publish={args.publish} | dry_run={args.dry_run}"
    )

    api = AdminApi(args.base_url, token, args.cookie, args.timeout)
    failed: list[str] = []
    try:
        for interior in interiors:
            log(f"{interior['id']}: {interior['title']}")
            try:
                import_interior(api, interior, images_root, state, overrides, args)
            except Exception as error:  # один битый интерьер не должен рушить весь заезд
                failed.append(interior["id"])
                log(f"  ! {interior['id']}: {error}")
    finally:
        state.save()
        api.close()

    if failed:
        log(f"Ошибки: {failed}")
        return 1
    log("Готово")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
