
from fastapi import HTTPException

from app.exceptions import AttributeValueNotFound
from app.models import (
    AttributeCreate,
    AttributeType,
    AttributeUpdate,
    AttributeValueCreate,
    AttributeValueUpdate,
)
from app.models.attributes import ColorPaletteCreate, ColorPaletteUpdate
from app.models.catalog_attributes import FILTER_TYPE_BY_VALUE_TYPE
from app.redis import SafeRedis
from app.repositories.attributes import AttributeRepository
from app.services.common import invalidate_all_filter_cache
from app.services.search import invalidate_attr_labels_cache
from app.utils.logging import get_logger

logger = get_logger("services.attributes")


def _with_type_consequences(patch: AttributeUpdate) -> AttributeUpdate:
    """Правка типа вместе со всем, что от типа зависит.

    Тип меняют и у характеристики со значениями: экран характеристик категорий
    приводит так записи, которые насоздавали поставщики («Цветовая температура,
    К» с типом «цвет»), а старые значения потом перепишет нейронка (NEC-430).
    Клиенту не нужно знать, какой фильтр полагается типу и что единица бывает
    только у числа: иначе это правило жило бы в каждом экране, который тип
    меняет. Явно присланные filter_type и is_filterable не перетираются.
    """
    data = patch.model_dump(exclude_unset=True)
    target = patch.value_type
    filter_type = FILTER_TYPE_BY_VALUE_TYPE.get(target)
    if filter_type:
        data.setdefault("filter_type", filter_type)
        data.setdefault("is_filterable", True)
    if target != AttributeType.NUMBER:
        data["unit"] = None
    return AttributeUpdate(**data)


class AttributeService:
    def __init__(self, repo: AttributeRepository, redis: SafeRedis):
        self.repo = repo
        self.redis = redis



    async def create_attribute(self, attribute: AttributeCreate) -> dict:
        created = await self.repo.create(attribute)
        await invalidate_all_filter_cache(self.redis)
        await invalidate_attr_labels_cache(self.redis)
        return dict(created)

    async def get_attributes(
        self,
        limit: int,
        offset: int,
        search: str | None = None,
        is_filterable: bool | None = None,
    ) -> list[dict]:
        attrs = await self.repo.get_all(limit, offset, search=search, is_filterable=is_filterable)
        return [dict(a) for a in attrs]

    async def get_attribute_by_id(self, attribute_id: int) -> dict:
        attr = await self.repo.get_by_id(attribute_id)
        if not attr:
            raise HTTPException(status_code=404, detail="Атрибут не найден")
        return dict(attr)

    async def update_attribute(self, attribute_id: int, attribute: AttributeUpdate) -> dict:
        current_attr = await self.repo.get_by_id(attribute_id)
        if not current_attr:
            raise HTTPException(status_code=404, detail="Атрибут не найден")

        # Значения тип не держат: у старых формат может не совпасть с новым
        # типом, и до прохода нейронки такое значение уходит без образца
        # (у цвета это render_type: color без hex).
        if attribute.value_type and attribute.value_type != current_attr['value_type']:
            attribute = _with_type_consequences(attribute)

        # RESTRICTION: Unit only for NUMBER
        target_type = attribute.value_type or current_attr['value_type']
        if attribute.unit and target_type != AttributeType.NUMBER:
            raise HTTPException(status_code=400, detail="Unit можно указывать только для числовых атрибутов")

        updated = await self.repo.update(attribute_id, attribute)
        await invalidate_all_filter_cache(self.redis)
        if attribute.name is not None:
            await invalidate_attr_labels_cache(self.redis)
        return dict(updated)

    async def delete_attribute(self, attribute_id: int):
        await self.repo.delete(attribute_id)
        await invalidate_all_filter_cache(self.redis)

    async def create_value(self, value: AttributeValueCreate) -> dict:
        # 1. Get attribute to check type
        attr = await self.repo.get_by_id(value.attribute_id)
        if not attr:
            raise HTTPException(status_code=404, detail="Атрибут не найден")
            
        # 2. Check field consistency
        attr_type = attr['value_type']
        if attr_type == AttributeType.COLOR:
            if not value.base_color_id:
                raise HTTPException(status_code=400, detail="Для атрибута типа COLOR обязателен base_color_id")
            base_color = await self.repo.get_color_palette_by_id(value.base_color_id)
            if not base_color:
                raise HTTPException(status_code=400, detail="Базовый цвет не найден в справочнике")
            if value.numeric_value:
                raise HTTPException(status_code=400, detail="Для атрибута типа COLOR нельзя указывать numeric_value")
        elif attr_type == AttributeType.NUMBER:
            if value.numeric_value is None:
                raise HTTPException(status_code=400, detail="Для атрибута типа NUMBER обязателен numeric_value")
            if value.color_hex:
                raise HTTPException(status_code=400, detail="Для атрибута типа NUMBER нельзя указывать color_hex")
        else: # TEXT or ENUM
            if value.color_hex or value.numeric_value:
                raise HTTPException(
                    status_code=400,
                    detail="Для этого типа атрибута нельзя указывать color_hex или numeric_value",
                )

        created_val = await self.repo.create_value(value)
        await invalidate_all_filter_cache(self.redis)
        return dict(created_val)

    async def get_attribute_values(self, attribute_id: int) -> list[dict]:
        vals = await self.repo.get_values(attribute_id)
        return [dict(v) for v in vals]

    async def get_attribute_values_with_usage(
        self, attribute_id: int, category_id: int | None = None
    ) -> list[dict]:
        await self.get_attribute_by_id(attribute_id)  # 404, если характеристики нет
        vals = await self.repo.get_values_with_usage(attribute_id, category_id)
        return [dict(v) for v in vals]

    async def update_value(self, value_id: int, data: AttributeValueUpdate) -> dict:
        existing = await self.repo.get_value_by_id(value_id)
        if not existing:
            raise AttributeValueNotFound(f"Значение с id={value_id} не найдено")

        await self.repo.update_value(value_id, data)
        # Словарь решает, что покажет фильтр, поэтому кэш фильтров переживает
        # правку значения ровно так же, как правку самой характеристики.
        await invalidate_all_filter_cache(self.redis)
        updated = await self.repo.get_value_by_id(value_id)
        return dict(updated)

    async def delete_value(self, value_id: int):
        await self.repo.delete_value(value_id)
        await invalidate_all_filter_cache(self.redis)

    # ==================== Color Palette ====================

    async def get_color_palette(self) -> list[dict]:
        rows = await self.repo.get_color_palette()
        return [dict(r) for r in rows]

    async def create_color_palette(self, data: ColorPaletteCreate) -> dict:
        row = await self.repo.create_color_palette(data.name, data.hex_code, data.sort_order)
        return dict(row)

    async def update_color_palette(self, color_id: int, data: ColorPaletteUpdate) -> dict:
        existing = await self.repo.get_color_palette_by_id(color_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Цвет не найден в справочнике")
        row = await self.repo.update_color_palette(color_id, data.name, data.hex_code, data.sort_order)
        return dict(row)

    async def delete_color_palette(self, color_id: int) -> None:
        existing = await self.repo.get_color_palette_by_id(color_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Цвет не найден в справочнике")
        await self.repo.delete_color_palette(color_id)
