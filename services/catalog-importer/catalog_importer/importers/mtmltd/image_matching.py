from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_COLLECTION_PHOTO_RE = re.compile(r"^i(\d+)$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ImageMatchResult:
    matched: dict[str, tuple[str, ...]]
    missing_collection_folder: tuple[str, ...]
    missing_main_photo: tuple[str, ...]
    no_images_found: tuple[str, ...]


def match_images(
    images_root: Path,
    product_collection_ids: dict[str, str],
) -> ImageMatchResult:
    """Сопоставляет товары с локальными файлами фото.

    Папка = collection_id, имя файла = product_id (главное фото) либо
    `i1`/`i2`/... (общие фото коллекции, по возрастанию номера). Файлы, чьё
    имя не совпадает ни с одним product_id и не подходит под `i<N>`
    (например рекламные фото коллекции с произвольным именем), молча
    игнорируются — это ожидаемо, не ошибка.
    """
    matched: dict[str, tuple[str, ...]] = {}
    missing_collection_folder: list[str] = []
    missing_main_photo: list[str] = []
    no_images_found: list[str] = []

    for sku, collection_id in sorted(product_collection_ids.items()):
        folder = images_root / collection_id
        if not folder.is_dir():
            missing_collection_folder.append(sku)
            continue

        files = [entry for entry in folder.iterdir() if entry.is_file()]
        main_photo = _find_main_photo(files, sku)
        collection_photos = _find_collection_photos(files)

        ordered = ([main_photo] if main_photo else []) + collection_photos
        if not ordered:
            no_images_found.append(sku)
            continue
        if main_photo is None:
            missing_main_photo.append(sku)
        matched[sku] = tuple(str(path) for path in ordered)

    return ImageMatchResult(
        matched=matched,
        missing_collection_folder=tuple(missing_collection_folder),
        missing_main_photo=tuple(missing_main_photo),
        no_images_found=tuple(no_images_found),
    )


def _find_main_photo(files: list[Path], sku: str) -> Path | None:
    candidates = sorted(f for f in files if f.stem.lower() == sku.lower())
    return candidates[0] if candidates else None


def _find_collection_photos(files: list[Path]) -> list[Path]:
    numbered: list[tuple[int, Path]] = []
    for f in files:
        match = _COLLECTION_PHOTO_RE.match(f.stem)
        if match:
            numbered.append((int(match.group(1)), f))
    numbered.sort(key=lambda pair: pair[0])
    return [path for _, path in numbered]
