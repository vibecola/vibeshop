"""Чтение журнала для админского экрана: страница, курсор, подписи.

Сервис отвечает за три вещи, которых нет в репозитории: разбор курсора,
подстановку человеческих имён одним батчем на страницу (а не запросом на
строку) и русские подписи действий из `ACTION_TITLES` — чтобы экран не заводил
второй набор формулировок, который разъехался бы с этим при первом же новом
действии.
"""
import base64
import binascii
import json
from datetime import UTC, datetime

import asyncpg

from app.models.activity import (
    ACTION_GROUP_ORDER,
    ACTION_GROUPS,
    ACTION_TITLES,
    ENTITY_TITLES,
    ActivityAction,
    ActivityActionCount,
    ActivityActor,
    ActivityActorsResponse,
    ActivityActorSummary,
    ActivityEntityCount,
    ActivityEntityRef,
    ActivityEventResponse,
    ActivityEventsResponse,
    ActivityOwner,
    ActivitySubject,
    ActivitySubjectsResponse,
    ActivitySummaryOwner,
    ActivitySummaryResponse,
)
from app.repositories.activity_log import ActivityLogRepository
from app.utils.logging import get_logger

logger = get_logger("services.activity_log")

# Порядок действий в фильтре — порядок перечисления, а не число событий:
# список, который перестраивается при каждом отборе, нельзя запомнить глазами.
_ACTION_ORDER = {str(action): i for i, action in enumerate(ActivityAction)}
_OTHER_GROUP = "Другое"


def encode_cursor(created_at: datetime, event_id: int) -> str:
    """Курсор — непрозрачная строка: внутри пара `(created_at, id)`, но клиент
    не должен её собирать сам, иначе формат keyset'а станет частью контракта."""
    raw = f"{created_at.astimezone(UTC).isoformat()}|{event_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, int] | None:
    """Непонятный курсор — это None, а не исключение: сломанная ссылка должна
    открыть первую страницу, а не 500."""
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        created_at, _, event_id = base64.urlsafe_b64decode(padded).decode().rpartition("|")
        return datetime.fromisoformat(created_at), int(event_id)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        logger.warning("Неразборный курсор журнала действий | cursor=%s", cursor[:64])
        return None


class ActivityLogService:
    def __init__(self, pool: asyncpg.Pool):
        self.repo = ActivityLogRepository(pool)

    async def list_events(
        self,
        *,
        cursor: str | None = None,
        limit: int = 50,
        **filters,
    ) -> ActivityEventsResponse:
        before = decode_cursor(cursor) if cursor else None
        # Берём на одну строку больше запрошенного: так видно, есть ли следующая
        # страница, без второго запроса с COUNT по растущей таблице.
        rows = await self.repo.list_events(before=before, limit=limit + 1, **filters)
        has_more = len(rows) > limit
        rows = rows[:limit]

        actor_ids = sorted({r["actor_user_id"] for r in rows if r["actor_user_id"]})
        company_ids = sorted({r["company_id"] for r in rows if r["company_id"]})
        specialist_ids = sorted({r["specialist_id"] for r in rows if r["specialist_id"]})
        refs: dict[str, list[int]] = {}
        for row in rows:
            if row["entity_id"]:
                refs.setdefault(row["entity_type"], []).append(row["entity_id"])

        actor_names = await self.repo.resolve_actor_names(actor_ids)
        companies, specialists = await self.repo.resolve_owner_names(
            company_ids, specialist_ids
        )
        titles = await self.repo.resolve_entity_titles(refs)

        items = [
            self._to_response(row, actor_names, companies, specialists, titles)
            for row in rows
        ]
        next_cursor = (
            encode_cursor(rows[-1]["created_at"], rows[-1]["id"]) if has_more and rows else None
        )
        return ActivityEventsResponse(items=items, next_cursor=next_cursor)

    async def list_actors(
        self,
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 100,
    ) -> ActivityActorsResponse:
        rows = await self.repo.list_actors(
            date_from=date_from, date_to=date_to, limit=limit
        )
        return ActivityActorsResponse(
            items=[
                ActivityActorSummary(
                    actor=ActivityActor(
                        id=row["actor_user_id"],
                        kind=row["actor_kind"],
                        label=row["actor_label"],
                        name=row["name"],
                    ),
                    events=row["events"],
                    last_event_at=row["last_event_at"],
                )
                for row in rows
            ]
        )

    async def search_subjects(self, query: str) -> ActivitySubjectsResponse:
        rows = await self.repo.search_subjects(query)

        def subjects(kind: str, items: list[dict]) -> list[ActivitySubject]:
            return [
                ActivitySubject(
                    kind=kind,
                    id=row["id"],
                    name=row["name"] or f"#{row['id']}",
                    deleted=bool(row["deleted"]),
                    events_30d=int(row["events_30d"] or 0),
                    last_event_at=row["last_event_at"],
                )
                for row in items
            ]

        return ActivitySubjectsResponse(
            companies=subjects("company", rows["companies"]),
            specialists=subjects("specialist", rows["specialists"]),
            admins=subjects("admin", rows["admins"]),
        )

    async def summary(self, **filters) -> ActivitySummaryResponse:
        rows = await self.repo.summary(**filters)

        counts = {row["action"]: int(row["n"]) for row in rows["actions"]}
        # Отмеченное действие остаётся в списке и с нулём: иначе его галочку
        # не снять, а отбор молча показывает пустую ленту.
        for action in filters.get("action") or []:
            counts.setdefault(action, 0)

        def group_rank(action: str) -> int:
            group = ACTION_GROUPS.get(action, _OTHER_GROUP)
            return ACTION_GROUP_ORDER.index(group) if group in ACTION_GROUP_ORDER else 99

        actions = [
            ActivityActionCount(
                action=action,
                title=ACTION_TITLES.get(action, action),
                group=ACTION_GROUPS.get(action, _OTHER_GROUP),
                count=count,
            )
            for action, count in sorted(
                counts.items(),
                key=lambda item: (group_rank(item[0]), _ACTION_ORDER.get(item[0], 999)),
            )
        ]

        return ActivitySummaryResponse(
            total=rows["total"],
            last_event_at=rows["last_event_at"],
            actions=actions,
            actors=[
                ActivityActorSummary(
                    actor=ActivityActor(
                        id=row["actor_user_id"],
                        kind=row["actor_kind"],
                        label=row["actor_label"],
                        name=row["name"],
                    ),
                    events=row["events"],
                    last_event_at=row["last_event_at"],
                )
                for row in rows["actors"]
            ],
            entities=[
                ActivityEntityCount(
                    type=row["entity_type"],
                    title=ENTITY_TITLES.get(row["entity_type"], row["entity_type"]),
                    count=int(row["n"]),
                )
                for row in rows["entities"]
            ],
            owner=await self._summary_owner(filters),
        )

    async def _summary_owner(self, filters: dict) -> ActivitySummaryOwner | None:
        """Про кого отбор — для карточки над лентой. Приходя по ссылке
        `?company_id=62`, экран знает только номер, а показать надо имя."""
        company_id = filters.get("company_id")
        specialist_id = filters.get("specialist_id")
        if company_id or specialist_id:
            companies, specialists = await self.repo.resolve_owner_names(
                [company_id] if company_id else [],
                [specialist_id] if specialist_id else [],
            )
            if company_id:
                return ActivitySummaryOwner(
                    kind="company", id=company_id, name=companies.get(company_id)
                )
            return ActivitySummaryOwner(
                kind="specialist", id=specialist_id, name=specialists.get(specialist_id)
            )
        actor_user_id = filters.get("actor_user_id")
        if actor_user_id:
            names = await self.repo.resolve_actor_names([actor_user_id])
            return ActivitySummaryOwner(
                kind="actor", id=actor_user_id, name=names.get(actor_user_id)
            )
        return None

    @staticmethod
    def _to_response(
        row,
        actor_names: dict[int, str],
        companies: dict[int, str],
        specialists: dict[int, str],
        titles: dict[tuple[str, int], str],
    ) -> ActivityEventResponse:
        entity_type = row["entity_type"]
        metadata = row["metadata"]
        if isinstance(metadata, str):
            # asyncpg отдаёт jsonb строкой, если кодек не зарегистрирован.
            metadata = json.loads(metadata)
        return ActivityEventResponse(
            id=row["id"],
            created_at=row["created_at"],
            actor=ActivityActor(
                id=row["actor_user_id"],
                kind=row["actor_kind"],
                label=row["actor_label"],
                name=actor_names.get(row["actor_user_id"]),
            ),
            source=row["source"],
            action=row["action"],
            # Незнакомое действие показывается как есть: увидеть в ленте
            # «updatedd» полезнее, чем ровный прочерк на месте события.
            action_title=ACTION_TITLES.get(row["action"], row["action"]),
            entity=ActivityEntityRef(
                type=entity_type,
                type_title=ENTITY_TITLES.get(entity_type, entity_type),
                id=row["entity_id"],
                title=titles.get((entity_type, row["entity_id"])),
            ),
            company=(
                ActivityOwner(id=row["company_id"], name=companies.get(row["company_id"]))
                if row["company_id"]
                else None
            ),
            specialist=(
                ActivityOwner(
                    id=row["specialist_id"], name=specialists.get(row["specialist_id"])
                )
                if row["specialist_id"]
                else None
            ),
            metadata=metadata or {},
            ip=row["ip"],
            user_agent=row["user_agent"],
        )
