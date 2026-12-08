"""Прайс мастера: работы из словаря или своими словами, с ценой-ориентиром.

Дизайн — docs/plans/2026-09-24-master-works-design.md. Здесь кабинетная
половина: чтение, замена прайса целиком, подсказки. Словарём (принять сырую
строку, свести к канону) распоряжается админ — отдельным куском.
"""
import app.typesense.sync as ts_sync
from app.exceptions import ForbiddenError, SpecialistNotFound
from app.models.activity import ActivityAction, ActivityEntity
from app.models.master_works import UNIT_TITLES, MasterWorksReplace, WorkUnit
from app.repositories.master_works import MasterWorksRepository
from app.repositories.specialists import SpecialistRepository
from app.services.activity import record_user_activity
from app.utils.logging import get_logger

logger = get_logger("services.master_works")

_MASTER = "master"


def group_works(specializations: list[dict], rows: list[dict], *, private: bool) -> list[dict]:
    """Строки прайса — по специализациям мастера.

    Группа есть у каждой специализации, в том числе пустая: кабинету нужно
    место, куда добавлять, а клиент пустые группы не получает (`private=False`).
    Типичная цена — подсказка мастеру и наружу не уходит.
    """
    by_specialization: dict[int, list[dict]] = {}
    for row in rows:
        by_specialization.setdefault(row["specialization_id"], []).append({
            "work_id": row["work_id"],
            "name": row["name"],
            "unit": row["unit"],
            "unit_label": UNIT_TITLES.get(row["unit"], ""),
            "price_from": row["price_from"],
            "price_to": row["price_to"],
            "is_canonical": row["is_canonical"],
            "typical_price_from": row["typical_price_from"] if private else None,
            "typical_price_to": row["typical_price_to"] if private else None,
        })
    groups = [
        {
            "specialization_id": specialization["id"],
            "specialization_name": specialization["name"],
            "items": by_specialization.get(specialization["id"], []),
        }
        for specialization in specializations
    ]
    return groups if private else [group for group in groups if group["items"]]


def unit_options() -> list[dict]:
    return [{"value": unit.value, "label": UNIT_TITLES[unit]} for unit in WorkUnit]


class MasterWorksService:
    def __init__(self, repo: MasterWorksRepository, specialists: SpecialistRepository):
        self.repo = repo
        self.specialists = specialists

    async def _master(self, user_id: int) -> dict:
        specialist = await self.specialists.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        if specialist.get("role") != _MASTER:
            raise ForbiddenError("Услуги и цены указывают только мастера")
        return specialist

    async def _response(self, specialist_id: int) -> dict:
        specializations = await self.repo.list_specializations(specialist_id)
        rows = await self.repo.list_specialist_works(specialist_id)
        return {
            "groups": group_works(specializations, rows, private=True),
            "units": unit_options(),
        }

    async def get_my_works(self, user_id: int) -> dict:
        specialist = await self._master(user_id)
        return await self._response(specialist["id"])

    async def public_works(self, specialist_id: int) -> list[dict]:
        """Прайс для карточки мастера — без пустых групп и типичных цен."""
        specializations = await self.repo.list_specializations(specialist_id)
        rows = await self.repo.list_specialist_works(specialist_id)
        return group_works(specializations, rows, private=False)

    async def suggest(self, user_id: int, specialization_id: int, query: str) -> list[dict]:
        await self._master(user_id)
        rows = await self.repo.suggest(specialization_id, " ".join(query.split()))
        return [{**row, "unit_label": UNIT_TITLES.get(row["unit"], "")} for row in rows]

    async def replace_my_works(self, user_id: int, data: MasterWorksReplace) -> dict:
        specialist = await self._master(user_id)
        items = [item.model_dump() for item in data.items]
        count = await self.repo.replace_specialist_works(specialist["id"], items)
        logger.info(f"replace_my_works | specialist_id={specialist['id']} count={count}")

        # Работы и их алиасы лежат в документе мастера: по ним его находят.
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist["id"]))
        # Событие про набор, а не про строку: PUT не говорит, какая из двадцати
        # изменилась, — как у контактов.
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.SPECIALIST,
            entity_id=specialist["id"],
            specialist_id=specialist["id"],
            metadata={
                "fields": ["works"],
                "works_count": count,
                "priced_count": sum(1 for item in items if item.get("price_from") is not None),
            },
        )
        return await self._response(specialist["id"])
