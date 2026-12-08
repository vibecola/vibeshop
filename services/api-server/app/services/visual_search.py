"""Сервис фото-поиска: фото -> (опц. кроп рамки) -> эмбеддинг (gRPC) -> топ товаров.

Клиент может прислать рамку предмета (crop x/y/w/h в долях 0..1 — как в примерке),
чтобы исключить фон ДО эмбеддинга: на замусоренном фоне это заметно поднимает
точность. Доли (а не пиксели) => координаты не зависят от размера/ресайза фото, и
клиенту не нужно знать исходное разрешение. Пиксели считаем здесь — от реальных
размеров уже декодированного изображения. Кроп на Pillow, дальше уходят обрезанные байты.
"""
from __future__ import annotations

import io

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError

from app.clients import visual_search as visual_search_client
from app.models.activity import ActivityAction, ActivityEntity
from app.repositories.visual_search import VisualSearchRepository
from app.services.activity import record_user_activity
from app.utils.image_processing import ALLOWED_FORMATS
from app.utils.logging import get_logger

logger = get_logger("services.visual_search")

CropBox = tuple[float, float, float, float]  # (x, y, w, h) в долях 0..1 исходного фото


def crop_image(image_bytes: bytes, box: CropBox) -> bytes:
    """Обрезать фото по рамке (x, y, w, h) в долях 0..1 → JPEG-байты.

    Доли умножаем на реальные размеры декодированного фото. Результат клампится в
    границы (клиент мог чуть выйти за край). Пустая/выходящая за пределы область →
    ValueError (роутер отдаст 400).
    """
    fx, fy, fw, fh = box
    try:
        img = Image.open(io.BytesIO(image_bytes), formats=ALLOWED_FORMATS)
        img.load()
    except (UnidentifiedImageError, OSError) as e:
        raise ValueError(f"не удалось открыть изображение: {e}") from e

    iw, ih = img.size
    left = max(0, min(round(fx * iw), iw))
    upper = max(0, min(round(fy * ih), ih))
    right = max(left, min(round((fx + fw) * iw), iw))
    lower = max(upper, min(round((fy + fh) * ih), ih))
    if right - left <= 0 or lower - upper <= 0:
        raise ValueError("рамка вне изображения или нулевой площади")

    cropped = img.convert("RGB").crop((left, upper, right, lower))
    out = io.BytesIO()
    cropped.save(out, format="JPEG", quality=95)
    return out.getvalue()


class VisualSearchService:
    def __init__(self, repo: VisualSearchRepository):
        self.repo = repo

    async def search_by_photo(
        self,
        image_bytes: bytes,
        company_id: int | None,
        k: int,
        crop: CropBox | None = None,
    ) -> list[dict]:
        """Топ-k похожих товаров по фото (company_id=None — по всему каталогу).

        crop=None — эмбеддим фото целиком; иначе сперва обрезаем рамкой предмета.
        Ошибку embed отдаёт клиент (503); некорректный кроп → 400.
        """
        if crop is not None:
            try:
                image_bytes = crop_image(image_bytes, crop)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=f"Некорректная рамка кропа: {e}")

        vec = await visual_search_client.embed_image(image_bytes)
        results = await self.repo.find_similar(vec, company_id, k)
        logger.info(
            f"search_by_photo | company={company_id} k={k} "
            f"crop={'yes' if crop else 'no'} found={len(results)}"
        )
        return results

    async def get_similarity_threshold(self) -> dict:
        return await self.repo.get_similarity_threshold()

    async def update_similarity_threshold(
        self, *, similarity_threshold_percent: float, admin_id: int | None
    ) -> dict:
        result = await self.repo.update_similarity_threshold(
            similarity_threshold_percent=similarity_threshold_percent,
            updated_by=admin_id,
        )
        await record_user_activity(
            self.repo.pool,
            actor_user_id=admin_id,
            action=ActivityAction.SETTINGS_CHANGED,
            entity_type=ActivityEntity.SETTINGS,
            metadata={
                "scope": "visual_search",
                "similarity_threshold_percent": similarity_threshold_percent,
            },
        )
        return result
