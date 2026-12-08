import asyncio

import asyncpg
from fastapi import HTTPException

import app.typesense.sync as ts_sync
from app.exceptions import ProductGroupExists
from app.models import UserType
from app.models.activity import ActivityAction, ActivityActorKind, ActivityEntity
from app.models.product_groups import ProductGroupCreate, ProductGroupUpdate
from app.repositories.categories import CategoryRepository
from app.repositories.companies import CompanyRepository
from app.repositories.product_groups import ProductGroupRepository
from app.services.activity import record_user_activity
from app.utils.activity_diff import build_changes
from app.utils.logging import get_logger

logger = get_logger("services.product_groups")


class ProductGroupService:
    def __init__(
        self,
        product_group_repo: ProductGroupRepository,
        company_repo: CompanyRepository,
        category_repo: CategoryRepository,
    ):
        self.product_group_repo = product_group_repo
        self.company_repo = company_repo
        self.category_repo = category_repo

    async def _verify_company_ownership(self, company_id: int, user_id: int):
        company = await self.company_repo.get_by_id(company_id)
        if not company or company["user_id"] != user_id:
            raise HTTPException(status_code=403, detail="Вы не владеете этой компанией")

    async def _verify_product_group_ownership(self, product_group_id: int, user_id: int):
        product_group = await self.product_group_repo.get_by_id(product_group_id)
        if not product_group:
            raise HTTPException(status_code=404, detail="Группа товаров не найдена")

        company = await self.company_repo.get_by_id(product_group["company_id"], is_admin=True)
        if not company or company["user_id"] != user_id:
            raise HTTPException(status_code=403, detail="Вы не владеете этой группой товаров")
        return product_group

    async def create_product_group(self, product_group: ProductGroupCreate, current_user: dict) -> dict:
        if current_user["user_type"] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(
                status_code=403,
                detail="Только администраторы и компании могут создавать группы товаров",
            )

        if current_user["user_type"] == UserType.COMPANY:
            if not getattr(product_group, "company_id", None):
                pass

            if getattr(product_group, "company_id", None):
                await self._verify_company_ownership(product_group.company_id, current_user["id"])

        product_data = product_group.model_dump()
        if current_user["user_type"] == UserType.COMPANY:
            if not product_data.get("company_id"):
                product_data["company_id"] = current_user["id"]
                pass

        category = await self.category_repo.get_by_id(product_group.category_id)
        if not category:
            raise HTTPException(
                status_code=404,
                detail=f"Категория с id={product_group.category_id} не найдена",
            )

        try:
            created = await self.product_group_repo.create_product_group(product_group)
            return dict(created)
        except ProductGroupExists as e:
            raise HTTPException(status_code=409, detail=str(e))

    async def get_product_groups(
        self,
        company_id: int | None,
        category_id: int | None,
        limit: int,
        offset: int,
    ) -> list[dict]:
        prods = await self.product_group_repo.get_product_groups(company_id, category_id, limit, offset)
        return [dict(p) for p in prods]

    async def get_product_group_by_id(self, product_group_id: int) -> dict:
        prod = await self.product_group_repo.get_by_id(product_group_id)
        if not prod:
            raise HTTPException(status_code=404, detail="Группа товаров не найдена")
        variation_attrs = await self.product_group_repo.get_variation_attributes(product_group_id)
        return {
            **dict(prod),
            "variation_attributes": [dict(a) for a in variation_attrs],
        }

    async def update_product_group(
        self,
        product_group_id: int,
        product_group: ProductGroupUpdate,
        current_user: dict,
    ) -> dict:
        if current_user["user_type"] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        old_group = await self.product_group_repo.get_by_id(product_group_id)

        if current_user["user_type"] == UserType.COMPANY:
            await self._verify_product_group_ownership(product_group_id, current_user["id"])

        if product_group.category_id is not None:
            # FK пропустил бы и надгробие объединения: категория существует, но её
            # нет ни в дереве, ни в выдаче, и товары молча исчезли бы с витрины.
            state = await self.category_repo.get_merge_state(product_group.category_id)
            if state is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Категория с id={product_group.category_id} не найдена",
                )
            if state["merged_into_id"] is not None:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Категория id={product_group.category_id} объединена с "
                        f"id={state['merged_into_id']} — выберите её"
                    ),
                )

        try:
            updated = await self.product_group_repo.update_product_group(product_group_id, product_group)
        except ProductGroupExists as e:
            raise HTTPException(status_code=409, detail=str(e))

        if not updated:
            raise HTTPException(status_code=404, detail="Группа товаров не найдена")

        # Сюда же ходит скрипт раскладки по X-Service-Token, у него `id = 0`:
        # пользователя 0 нет, и запись назвала бы несуществующего человека.
        by_service = bool(current_user.get("service"))
        await record_user_activity(
            self.product_group_repo.pool,
            actor_user_id=None if by_service else current_user["id"],
            actor_kind=ActivityActorKind.SERVICE if by_service else None,
            actor_label="service-token" if by_service else None,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.PRODUCT_GROUP,
            entity_id=product_group_id,
            company_id=updated.get("company_id"),
            metadata=build_changes(
                product_group.model_dump(exclude_unset=True),
                entity=ActivityEntity.PRODUCT_GROUP,
                before=old_group,
            ),
        )

        category_changed = (
            old_group is not None
            and old_group.get("category_id") != updated.get("category_id")
        )
        if category_changed:
            asyncio.create_task(
                ts_sync.resync_product_group_products(
                    self.product_group_repo.pool,
                    product_group_id,
                )
            )

        return dict(updated)

    async def delete_product_group(self, product_group_id: int, current_user: dict):
        if current_user["user_type"] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        if current_user["user_type"] == UserType.COMPANY:
            await self._verify_product_group_ownership(product_group_id, current_user["id"])

        try:
            await self.product_group_repo.delete_product_group(product_group_id)
        except asyncpg.RaiseError as e:
            raise HTTPException(status_code=409, detail=str(e))

    async def restore_product_group(self, product_group_id: int, current_user: dict) -> bool:
        if current_user["user_type"] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        if current_user["user_type"] == UserType.COMPANY:
            await self._verify_product_group_ownership(product_group_id, current_user["id"])

        res = await self.product_group_repo.restore_product_group(product_group_id)
        if not res:
            raise HTTPException(status_code=404, detail="Группа товаров не найдена")
        return True

    async def _verify_group_exists(self, group_id: int):
        group = await self.product_group_repo.get_by_id(group_id)
        if not group:
            raise HTTPException(status_code=404, detail="Группа товаров не найдена")

    async def get_variation_attributes(self, group_id: int) -> list[dict]:
        await self._verify_group_exists(group_id)
        rows = await self.product_group_repo.get_variation_attributes(group_id)
        return [dict(r) for r in rows]

    async def add_variation_attribute(self, group_id: int, attribute_id: int, current_user: dict) -> list[dict]:
        if current_user["user_type"] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")
        if current_user["user_type"] == UserType.COMPANY:
            await self._verify_product_group_ownership(group_id, current_user["id"])
        await self.product_group_repo.add_variation_attribute(group_id, attribute_id)
        return await self.get_variation_attributes(group_id)

    async def set_variation_attributes(
        self,
        group_id: int,
        attribute_ids: list[int],
        current_user: dict,
    ) -> list[dict]:
        if current_user["user_type"] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")
        if current_user["user_type"] == UserType.COMPANY:
            await self._verify_product_group_ownership(group_id, current_user["id"])
        await self.product_group_repo.set_variation_attributes(group_id, attribute_ids)
        return await self.get_variation_attributes(group_id)

    async def remove_variation_attribute(self, group_id: int, attribute_id: int, current_user: dict) -> None:
        if current_user["user_type"] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")
        if current_user["user_type"] == UserType.COMPANY:
            await self._verify_product_group_ownership(group_id, current_user["id"])
        deleted = await self.product_group_repo.remove_variation_attribute(group_id, attribute_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Ось вариации не найдена")
