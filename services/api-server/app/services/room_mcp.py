from typing import Literal

from app.exceptions import NotFoundError, ValidationError
from app.redis import SafeRedis
from app.repositories.categories import CategoryRepository
from app.repositories.room_mcp import RoomMcpRepository
from app.repositories.rooms import RoomRepository
from app.services.rooms import RoomService


class RoomMcpService:
    def __init__(
        self,
        room_repo: RoomRepository,
        category_repo: CategoryRepository,
        mcp_repo: RoomMcpRepository,
        redis: SafeRedis,
    ):
        self.room_repo = room_repo
        self.mcp_repo = mcp_repo
        self.room_service = RoomService(room_repo, category_repo, redis)

    @staticmethod
    def _path(category_id: int, categories: dict[int, dict]) -> str:
        names: list[str] = []
        current_id: int | None = category_id
        visited: set[int] = set()
        while current_id is not None and current_id not in visited:
            visited.add(current_id)
            current = categories.get(current_id)
            if current is None:
                break
            names.append(current["name"])
            current_id = current.get("parent_id")
        return " / ".join(reversed(names))

    async def _catalog(self, include_empty: bool = True) -> tuple[list[dict], dict[int, dict]]:
        rows = await self.mcp_repo.get_catalog_rows()
        categories = {row["id"]: dict(row) for row in rows}
        for category in categories.values():
            category["path"] = self._path(category["id"], categories)
            category["subcategories"] = []
            category["is_leaf"] = True
        roots: list[dict] = []
        for category in categories.values():
            if not include_empty and category["subtree_product_count"] == 0:
                continue
            parent = categories.get(category.get("parent_id"))
            if parent is not None and (include_empty or parent["subtree_product_count"] > 0):
                parent["subcategories"].append(category)
                parent["is_leaf"] = False
            else:
                roots.append(category)
        return roots, categories

    async def get_catalog(self, include_empty: bool = True) -> dict:
        roots, _ = await self._catalog(include_empty)
        return {"categories": roots}

    async def inspect_category(
        self, category_id: int, *, include_descendants: bool, sample_limit: int
    ) -> dict:
        _, categories = await self._catalog()
        category = categories.get(category_id)
        if category is None:
            raise NotFoundError(f"Категория с id={category_id} не найдена")
        products, _ = await self.mcp_repo.list_category_products(
            category_id, include_descendants=include_descendants, limit=sample_limit, offset=0
        )
        linked_rooms = await self.mcp_repo.get_linked_rooms([category_id])
        return {
            "category": category,
            "attributes": await self.mcp_repo.get_category_attributes(category_id),
            "sample_products": self._products_with_paths(products, categories),
            "linked_rooms": [{"id": room["id"], "name": room["name"]} for room in linked_rooms],
        }

    async def list_category_products(
        self,
        category_id: int,
        *,
        include_descendants: bool,
        limit: int,
        offset: int,
        search: str | None,
    ) -> dict:
        _, categories = await self._catalog()
        if category_id not in categories:
            raise NotFoundError(f"Категория с id={category_id} не найдена")
        products, total = await self.mcp_repo.list_category_products(
            category_id,
            include_descendants=include_descendants,
            limit=limit,
            offset=offset,
            search=search,
        )
        return {
            "items": self._products_with_paths(products, categories),
            "total": total,
            "limit": limit,
            "offset": offset,
            "next_offset": offset + limit if offset + limit < total else None,
        }

    def _products_with_paths(self, products: list[dict], categories: dict[int, dict]) -> list[dict]:
        result = []
        for product in products:
            item = dict(product)
            item["attributes"] = item.get("attributes") or {}
            item["category_path"] = self._path(item["category_id"], categories)
            result.append(item)
        return result

    async def list_rooms(self) -> dict:
        rooms = await self.room_service.get_all()
        counts = await self.mcp_repo.get_effective_counts_by_room()
        _, categories = await self._catalog()
        return {
            "rooms": [
                self._room_context(room, categories, counts.get(room["id"], 0)) for room in rooms
            ]
        }

    async def get_room_categories(self, room_id: int) -> dict:
        room = await self.room_service.get_by_id(room_id)
        _, categories = await self._catalog()
        category_ids = await self.room_repo.get_room_category_ids(room_id)
        count = await self.mcp_repo.count_effective_products(category_ids)
        return {"room": self._room_context(room, categories, count), "category_ids": category_ids}

    @staticmethod
    def _room_context(room: dict, categories: dict[int, dict], count: int) -> dict:
        linked = []
        for raw in room.get("categories", []):
            category = categories.get(raw["id"])
            linked.append(
                {
                    "id": raw["id"],
                    "name": raw["name"],
                    "path": category["path"] if category else raw["name"],
                    "subtree_product_count": category["subtree_product_count"] if category else 0,
                }
            )
        return {
            "id": room["id"],
            "name": room["name"],
            "sort_order": room.get("sort_order", 0),
            "image_url": room.get("image_url"),
            "thumbnail_url": room.get("thumbnail_url"),
            "categories": linked,
            "effective_product_count": count,
        }

    async def preview_change(
        self,
        room_id: int,
        operation: Literal["set", "add", "remove"],
        category_ids: list[int],
    ) -> dict:
        if await self.room_repo.get_by_id(room_id) is None:
            raise NotFoundError(f"Комната с id={room_id} не найдена")
        requested = list(dict.fromkeys(category_ids))
        states = await self.mcp_repo.get_category_states(requested)
        states_by_id = {state["id"]: state for state in states}
        missing = [item for item in requested if item not in states_by_id]
        if missing:
            raise NotFoundError(f"Категории не найдены: {missing}")
        if operation != "remove":
            # Объединённой категории в таблице нет (миграция 168) — её id отсеется
            # выше как «не найдена».
            unavailable = [state["id"] for state in states if not state["is_verified"]]
            if unavailable:
                raise ValidationError(
                    f"Категории недоступны для привязки (не верифицированы): {unavailable}"
                )
        before = await self.room_repo.get_room_category_ids(room_id)
        if operation == "set":
            after = requested
        elif operation == "add":
            after = list(dict.fromkeys([*before, *requested]))
        else:
            removed_set = set(requested)
            after = [item for item in before if item not in removed_set]
        conflicts = await self.mcp_repo.find_ancestor_conflicts(after)
        if conflicts:
            details = ", ".join(
                f"{row['category_id']}→{row['ancestor_id']} ({row['ancestor_name']})"
                for row in conflicts
            )
            raise ValidationError(
                f"Нельзя одновременно привязать родительскую и дочернюю категории: {details}"
            )
        before_set, after_set = set(before), set(after)
        added = [item for item in after if item not in before_set]
        removed = [item for item in before if item not in after_set]
        product_impact = await self.mcp_repo.get_product_impact(before, after)
        warnings = [
            f"Категория {link['category_id']} уже привязана к комнате "
            f"«{link['name']}» (id={link['id']})"
            for link in await self.mcp_repo.get_linked_rooms(added)
            if link["id"] != room_id
        ]
        return {
            "ok": True,
            "operation": operation,
            "room_id": room_id,
            "before": before,
            "after": after,
            "added": added,
            "removed": removed,
            "already_present": [item for item in requested if item in before_set],
            "not_present": [item for item in requested if item not in before_set],
            "product_impact": product_impact,
            "warnings": warnings,
            "sync_scheduled": False,
        }

    async def apply_change(
        self,
        room_id: int,
        operation: Literal["set", "add", "remove"],
        category_ids: list[int],
    ) -> dict:
        preview = await self.preview_change(room_id, operation, category_ids)
        if preview["after"] != preview["before"]:
            await self.room_service.set_categories(room_id, preview["after"])
            preview["sync_scheduled"] = True
        return preview
