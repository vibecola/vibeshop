"""Раскладка товаров папки поставщика по полкам.

Папку сопоставили с разделом («Декор») — товары лежат в узле, покупатель не видит
их ни на одной полке. Здесь компания получает обзор папки с подсказками полок по
названию и кладёт товары на полку одним запросом. Положенное помечается 'manual',
и импорт его больше не двигает (миграция 170).
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter, defaultdict
from collections.abc import Mapping

import asyncpg
from fastapi import HTTPException, status

from app.redis import SafeRedis
from app.repositories.categories import CategoryRepository
from app.repositories.category_placement import CategoryPlacementRepository
from app.services.category_suggestions import BranchKnowledge, Suggestion, build_knowledge, suggest_all
from app.typesense.sync import resync_product_groups
from app.utils.category_paths import category_paths
from app.utils.logging import get_logger

logger = get_logger("services.category_placement")

# Знание о ветке меняется, когда товары ложатся на полки. Устаревание на десять
# минут безвредно: это подсказка, а не запись.
BRANCH_CACHE_SECONDS = 600

# asyncio держит на задачу только слабую ссылку — без множества её соберёт GC.
_pending_resyncs: set[asyncio.Task] = set()


def _schedule_resync(pool: asyncpg.Pool, group_ids: list[int]) -> None:
    if not group_ids:
        return
    task = asyncio.create_task(resync_product_groups(pool, group_ids))
    _pending_resyncs.add(task)
    task.add_done_callback(_pending_resyncs.discard)


def _children(rows: list[Mapping]) -> dict[int, list[int]]:
    children: dict[int, list[int]] = defaultdict(list)
    for row in rows:
        if row["parent_id"] is not None:
            children[row["parent_id"]].append(row["id"])
    return children


def _branch_leaves(section_id: int, rows: list[Mapping], children: dict[int, list[int]]) -> dict[int, str]:
    names = {row["id"]: row["name"] for row in rows}
    leaves: dict[int, str] = {}
    stack = list(children.get(section_id, []))
    seen: set[int] = set()
    while stack:
        category_id = stack.pop()
        if category_id in seen:
            continue
        seen.add(category_id)
        kids = children.get(category_id, [])
        if kids:
            stack.extend(kids)
        else:
            leaves[category_id] = names[category_id]
    return leaves


def _card(group: Mapping, suggestion: Suggestion | None = None) -> dict:
    card = {
        "group_id": group["group_id"],
        "name": group["name"],
        "thumbnail": group["thumbnail_url"],
        "products": group["products"],
    }
    if suggestion is not None:
        card["matched"] = list(suggestion.matched)
    return card


class CategoryPlacementService:
    def __init__(
        self,
        repo: CategoryPlacementRepository,
        category_repo: CategoryRepository,
        redis: SafeRedis,
        pool: asyncpg.Pool,
    ):
        self.repo = repo
        self.category_repo = category_repo
        self.redis = redis
        self.pool = pool

    async def overview(
        self,
        company_id: int,
        norm: str,
        source_path_raw: str,
        target_id: int | None,
        section_id: int | None,
    ) -> dict:
        rows = await self.category_repo.get_all(verified_only=True)
        paths = category_paths(rows)
        children = _children(rows)
        groups = await self.repo.folder_groups(company_id, norm)

        def describe(category_id: int | None) -> dict | None:
            if category_id is None:
                return None
            return {
                "id": category_id,
                "path": paths.get(category_id, f"категория №{category_id}"),
                "is_leaf": not children.get(category_id),
            }

        section = section_id if section_id is not None else target_id
        is_section = section is not None and bool(children.get(section))

        in_section = [g for g in groups if is_section and g["category_id"] == section]
        waiting = in_section + [g for g in groups if is_section and g["category_id"] is None]

        suggestions: list[dict] = []
        unsuggested: list[dict] = []
        if waiting:
            leaves = _branch_leaves(section, rows, children)
            knowledge = await self._knowledge(section, leaves)
            by_leaf: dict[int, list[dict]] = defaultdict(list)
            for group, suggestion in zip(waiting, suggest_all(knowledge, [g["name"] for g in waiting])):
                if suggestion is None:
                    unsuggested.append(_card(group))
                else:
                    by_leaf[suggestion.category_id].append(_card(group, suggestion))
            suggestions = [
                {"category": {"id": leaf, "path": paths[leaf]}, "groups": cards}
                for leaf, cards in sorted(by_leaf.items(), key=lambda item: (-len(item[1]), paths[item[0]]))
            ]

        manual = Counter(
            g["category_id"] for g in groups if g["category_source"] == "manual" and g["category_id"] is not None
        )
        placed = [
            {"category": {"id": category_id, "path": paths.get(category_id, f"категория №{category_id}")},
             "groups": count}
            for category_id, count in manual.most_common()
        ]

        return {
            "folder": {"source_path_raw": source_path_raw, "source_path_norm": norm, "target": describe(target_id)},
            "section": describe(section),
            "totals": {
                "groups": len(groups),
                "products": sum(g["products"] for g in groups),
                "in_section": len(in_section),
                "waiting": len(waiting),
                "manual": sum(1 for g in groups if g["category_source"] == "manual"),
                "following": sum(
                    1 for g in groups if g["category_source"] == "import" and g["category_id"] is not None
                ),
            },
            "suggestions": suggestions,
            "unsuggested": unsuggested,
            "placed": placed,
        }

    async def _knowledge(self, section_id: int, leaves: dict[int, str]) -> BranchKnowledge:
        key = f"placement:branch:{section_id}"
        cached = await self.redis.get(key)
        if cached:
            try:
                return BranchKnowledge.from_json(json.loads(cached))
            except (ValueError, KeyError, TypeError):
                logger.warning("кэш знания о ветке %s не читается, пересчитываем", section_id)
        items = await self.repo.leaf_product_names(list(leaves))
        knowledge = build_knowledge(leaves, [(item["category_id"], item["name"]) for item in items])
        await self.redis.set(key, json.dumps(knowledge.to_json(), ensure_ascii=False), ex=BRANCH_CACHE_SECONDS)
        return knowledge

    async def place(self, company_id: int, group_ids: list[int], category_id: int) -> dict:
        category = await self.category_repo.get_by_id(category_id)
        if category is None:
            state = await self.category_repo.get_merge_state(category_id)
            if state is not None and state["merged_into_id"] is not None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Полка id={category_id} объединена с id={state['merged_into_id']}. Выберите её.",
                )
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Полка id={category_id} не найдена.")
        if not category["is_verified"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Эта полка ещё не проверена. Выберите другую.",
            )

        unique = list(dict.fromkeys(group_ids))
        moved = await self.repo.place(company_id, unique, category_id)
        if moved is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Часть товаров не найдена. Обновите страницу.",
            )
        _schedule_resync(self.pool, moved)

        rows = await self.category_repo.get_all(verified_only=True)
        path = category_paths(rows).get(category_id, category.get("name", f"категория №{category_id}"))
        return {"moved": len(moved), "category": {"id": category_id, "path": path}}

    async def follow_folder(self, company_id: int, group_ids: list[int], targets: dict[str, int | None]) -> dict:
        unique = list(dict.fromkeys(group_ids))
        folders = await self.repo.group_folders(company_id, unique)
        if len(folders) != len(unique):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Часть товаров не найдена. Обновите страницу.",
            )
        by_id = {row["id"]: row["source_category_norm"] for row in folders}
        if any(by_id[group_id] is None for group_id in unique):
            # Без папки «брать из выгрузки» значило бы снять категорию.
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="У товара нет папки выгрузки — брать категорию неоткуда. Выберите её вручную.",
            )
        assignments = [(group_id, targets.get(by_id[group_id])) for group_id in unique]
        moved = await self.repo.follow(company_id, assignments)
        _schedule_resync(self.pool, moved)
        return {"moved": len(moved), "category": None}

    async def summary(self, company_id: int) -> list[dict]:
        rows = await self.category_repo.get_all(verified_only=True)
        known = {row["id"] for row in rows}
        sections = sorted(parent for parent in _children(rows) if parent in known)
        if not sections:
            return []
        paths = category_paths(rows)
        found = await self.repo.section_summary(company_id, sections)
        return [
            {
                "source_path_norm": row["source_category_norm"],
                "category": {"id": row["category_id"], "path": paths.get(row["category_id"], "")},
                "groups": row["groups"],
                "products": row["products"],
            }
            for row in found
        ]
