"""FeedSource для проектов: kind → фильтр, строки БД → Candidate и карточка.

author_key: "specialist:<id>" или "platform" (админский проект без специалиста).
Автор карточки: специалист по своей записи, иначе редакция — имя из
author_name, как в ProjectDetailResponse, с логотипом платформы.
share_code/share_url считаются от id (short_code, префикс 'i'), как у детальной
ручки проекта.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from app.config import settings
from app.models.feed import PLATFORM_AUTHOR_NAME, PLATFORM_AVATAR_URL, FeedKind, kind_filter, kind_from_row
from app.repositories.feed import FeedRepository
from app.services.feed.ranking import ALGO, Candidate, score_candidates
from app.utils.short_code import build_share_url, encode_id


def build_project_item(row: Mapping, position: int) -> dict:
    if row.get("specialist_id") is not None and not row.get("created_by_admin"):
        author = {
            "type": "specialist",
            "id": int(row["specialist_id"]),
            "name": row.get("specialist_name") or "",
            "avatar_url": row.get("specialist_avatar"),
            "is_verified": bool(row.get("specialist_is_verified")),
        }
    else:
        author = {
            "type": "platform",
            "id": None,
            "name": (row.get("author_name") or "").strip() or PLATFORM_AUTHOR_NAME,
            "avatar_url": PLATFORM_AVATAR_URL,
            "is_verified": True,
        }
    project_id = int(row["id"])
    return {
        "id": project_id,
        "kind": kind_from_row(row).value,
        "title": row.get("name") or "Проект",
        "description": row.get("description"),
        "images": list(row.get("images") or []),
        "author": author,
        "attributes": list(row.get("attributes") or []),
        "product_count": int(row.get("product_count") or 0),
        "share_code": encode_id(project_id),
        "share_url": build_share_url("interior", project_id),
        "position": position,
    }


class ProjectsFeedSource:
    entity_type = "project"
    algo = ALGO

    def __init__(self, repo: FeedRepository):
        self._repo = repo

    async def candidates(self, kind: str, *, feed_id: str) -> list[Candidate]:
        # feed_id источнику проектов не нужен: кандидатов меньше двухсот, пул
        # не урезается и случайной выборки в нём нет. Параметр есть ради
        # одного протокола с товарным источником.
        try:
            feed_kind = FeedKind(kind)
        except ValueError as e:
            raise ValueError(f"Неизвестный kind: {kind!r}") from e
        project_type, is_idea = kind_filter(feed_kind)
        rows = await self._repo.list_project_candidates(project_type=project_type, is_idea=is_idea)
        result: list[Candidate] = []
        for r in rows:
            specialist_id = r.get("specialist_id")
            author_key = (
                "platform" if r.get("created_by_admin") or specialist_id is None else f"specialist:{specialist_id}"
            )
            result.append(Candidate(
                id=int(r["id"]),
                author_key=author_key,
                quality_score=float(r.get("quality_score") or 0.0),
                created_at=r["created_at"],
                impressions_30d=int(r.get("impressions_30d") or 0),
                views_30d=int(r.get("views_30d") or 0),
                manual_rank=r.get("priority_rank"),
            ))
        return result

    def score(self, candidates: Sequence[Candidate], *, now: datetime) -> dict[int, float]:
        return score_candidates(
            candidates,
            now=now,
            tau_days=settings.FEED_FRESHNESS_TAU_DAYS,
            smoothing=settings.ANALYTICS_CTR_MIN_IMPRESSIONS,
        )

    def random_order(self, kind: str) -> bool:
        # «Интерьеры» — случайный порядок на каждое открытие: объектов в табе
        # мало, и перемешивание окнами по баллу выдавало всем один порядок.
        return kind == FeedKind.INTERIOR.value

    async def cards(self, ids: list[int], start_position: int, *, kind: str) -> list[dict]:
        # kind не нужен: у табов проектов нет фильтра, который надо перепроверять.
        rows = await self._repo.get_project_cards(ids)
        # Нумеруем по месту id в снимке, а не по номеру строки: карточки
        # удалённого между снимком и запросом проекта в rows нет, и
        # enumerate сдвинул бы позиции всех следующих на единицу. Позиция
        # уезжает в аналитику, где из неё считают среднее место в ленте.
        offsets = {project_id: index for index, project_id in enumerate(ids)}
        return [build_project_item(row, start_position + offsets[int(row["id"])]) for row in rows]
