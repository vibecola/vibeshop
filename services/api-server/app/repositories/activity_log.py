"""Чтение журнала действий: лента, акторы, подписи объектов.

Отдельный класс от `ActivityRepository`, которая только пишет. Разделение не
ради симметрии: запись вызывается из полутора сотен мест и обязана быть
однострочной и дешёвой, а чтение — это фильтры, keyset-пагинация и резолв имён
по пяти таблицам. В одном классе эти две жизни мешали бы друг другу.
"""
from datetime import datetime
from typing import Any

import asyncpg

# Откуда брать подпись объекта: таблица и выражение на каждый тип сущности.
# Типы без своей строки (settings, typesense, import, account) подписи не имеют —
# объектом там является синглтон или сам актор.
_ENTITY_TITLE_SOURCES: dict[str, tuple[str, str]] = {
    "product": ("mydb.products", "name"),
    "company": ("mydb.companies", "name"),
    "specialist": ("mydb.specialists", "full_name"),
    "project": ("mydb.projects", "name"),
    "article": ("mydb.articles", "title"),
    "video_post": ("mydb.video_posts", "title"),
    "category": ("mydb.categories", "name"),
    "user": ("mydb.users", "COALESCE(NULLIF(email, ''), username)"),
    "invite_code": ("mydb.invite_codes", "token"),
}


def escape_like(value: str) -> str:
    """Экранировать спецсимволы LIKE: «100%» ищется как текст, а не шаблон."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _actions(action: str | list[str] | None) -> list[str]:
    if not action:
        return []
    return [action] if isinstance(action, str) else [a for a in action if a]


def _filter_clauses(
    *,
    actor_user_id: int | None = None,
    company_id: int | None = None,
    specialist_id: int | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    action: str | list[str] | None = None,
    actor_kind: str | None = None,
    source: str | None = None,
    job_id: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> tuple[list[str], list[Any]]:
    """Условия отбора: одни на ленту и на сводку.

    Сводка обязана считать ровно то, что показывает лента; два набора условий
    разошлись бы на первом новом фильтре, и числа над лентой перестали бы с ней
    сходиться.
    """
    where: list[str] = []
    params: list[Any] = []

    def add(sql: str, value: Any) -> None:
        params.append(value)
        where.append(sql.format(n=len(params)))

    if actor_user_id is not None:
        add("actor_user_id = ${n}", actor_user_id)
    if company_id is not None:
        add("company_id = ${n}", company_id)
    if specialist_id is not None:
        add("specialist_id = ${n}", specialist_id)
    if entity_type:
        add("entity_type = ${n}", entity_type)
    if entity_id is not None:
        add("entity_id = ${n}", entity_id)
    actions = _actions(action)
    if actions:
        add("action = ANY(${n}::text[])", actions)
    if actor_kind:
        add("actor_kind = ${n}", actor_kind)
    if job_id:
        # Индекса по metadata нет и не нужно: фильтр по задаче зовут с экрана
        # вместе с компанией, а выборку по компании индекс покрывает.
        add("metadata->>'job_id' = ${n}", job_id)
    if source:
        add("source = ${n}", source)
    if date_from is not None:
        add("created_at >= ${n}", date_from)
    if date_to is not None:
        add("created_at <= ${n}", date_to)
    return where, params


def _where(where: list[str]) -> str:
    return f"WHERE {' AND '.join(where)}" if where else ""


# Сколько событий у владельца или автора за 30 дней и когда было последнее.
# Подзапросы, а не JOIN с группировкой: каждый ложится на свой индекс
# `(… , created_at DESC)`, и найденных строк в поиске всего несколько.
_SUBJECT_STATS = """
    (SELECT COUNT(*) FROM mydb.activity_events e
      WHERE e.{column} = {alias}.id
        AND e.created_at >= now() - interval '30 days') AS events_30d,
    (SELECT MAX(e.created_at) FROM mydb.activity_events e
      WHERE e.{column} = {alias}.id) AS last_event_at
"""


class ActivityLogRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_events(
        self,
        *,
        before: tuple[datetime, int] | None = None,
        limit: int = 50,
        **filters: Any,
    ) -> list[asyncpg.Record]:
        """Страница ленты.

        Курсор — `(created_at, id)`, не offset: таблица append-only и растёт
        вечно, а offset на сотне тысяч строк перечитывает их все. Сравнение
        кортежей ложится на индекс `(created_at DESC)`, а уникальный id работает
        tie-breaker'ом: события одной миллисекунды не могут ни повториться, ни
        пропасть между страницами.
        """
        where, params = _filter_clauses(**filters)
        if before is not None:
            params.extend(before)
            where.append(f"(created_at, id) < (${len(params) - 1}, ${len(params)})")

        params.append(limit)
        clause = _where(where)
        return await self.pool.fetch(
            f"""
            SELECT id, created_at, actor_user_id, actor_kind, actor_label,
                   company_id, specialist_id, action, entity_type, entity_id,
                   source, metadata, ip, user_agent
            FROM mydb.activity_events
            {clause}
            ORDER BY created_at DESC, id DESC
            LIMIT ${len(params)}
            """,
            *params,
        )

    async def list_actors(
        self,
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 100,
    ) -> list[asyncpg.Record]:
        """Кто сколько сделал за период — это и есть «действия каждого
        администратора» из постановки. Машинные акторы группируются по
        `actor_label`: иначе все они слились бы в одну строку с пустым id.
        """
        params: list[Any] = []
        where: list[str] = []
        if date_from is not None:
            params.append(date_from)
            where.append(f"created_at >= ${len(params)}")
        if date_to is not None:
            params.append(date_to)
            where.append(f"created_at <= ${len(params)}")
        params.append(limit)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        return await self.pool.fetch(
            f"""
            SELECT e.actor_user_id,
                   e.actor_kind,
                   e.actor_label,
                   COUNT(*)          AS events,
                   MAX(e.created_at) AS last_event_at,
                   MAX(COALESCE(NULLIF(u.email, ''), u.username)) AS name
            FROM mydb.activity_events e
            LEFT JOIN mydb.users u ON u.id = e.actor_user_id
            {clause}
            GROUP BY e.actor_user_id, e.actor_kind, e.actor_label
            ORDER BY events DESC, last_event_at DESC
            LIMIT ${len(params)}
            """,
            *params,
        )

    async def search_subjects(self, query: str, *, limit: int = 5) -> dict[str, list[dict]]:
        """Компании, специалисты и администраторы по части имени, почты, логина.

        Удалённые профили не отфильтровываются: «что происходило с компанией,
        которую удалили» — один из главных вопросов к журналу. Точное совпадение
        и живые профили идут первыми.
        """
        pattern = f"%{escape_like(query.strip())}%"
        exact = query.strip().lower()
        companies = await self.pool.fetch(
            f"""
            SELECT c.id, c.name, c.deleted_at IS NOT NULL AS deleted,
                   {_SUBJECT_STATS.format(column="company_id", alias="c")}
            FROM mydb.companies c
            WHERE c.name ILIKE $1
            ORDER BY lower(c.name) = $2 DESC, c.deleted_at IS NOT NULL, c.name
            LIMIT $3
            """,
            pattern,
            exact,
            limit,
        )
        specialists = await self.pool.fetch(
            f"""
            SELECT s.id, s.full_name AS name, s.deleted_at IS NOT NULL AS deleted,
                   {_SUBJECT_STATS.format(column="specialist_id", alias="s")}
            FROM mydb.specialists s
            WHERE s.full_name ILIKE $1
            ORDER BY lower(s.full_name) = $2 DESC, s.deleted_at IS NOT NULL, s.full_name
            LIMIT $3
            """,
            pattern,
            exact,
            limit,
        )
        admins = await self.pool.fetch(
            f"""
            SELECT u.id,
                   COALESCE(NULLIF(u.email, ''), u.username) AS name,
                   u.deleted_at IS NOT NULL AS deleted,
                   {_SUBJECT_STATS.format(column="actor_user_id", alias="u")}
            FROM mydb.users u
            WHERE u.user_type::text = 'admin'
              AND (u.email ILIKE $1 OR u.username ILIKE $1)
            ORDER BY lower(COALESCE(NULLIF(u.email, ''), u.username)) = $2 DESC,
                     u.deleted_at IS NOT NULL, name
            LIMIT $3
            """,
            pattern,
            exact,
            limit,
        )
        return {
            "companies": [dict(r) for r in companies],
            "specialists": [dict(r) for r in specialists],
            "admins": [dict(r) for r in admins],
        }

    async def summary(self, *, top_actors: int = 8, **filters: Any) -> dict[str, Any]:
        """Числа к отбору ленты: всего, по действиям, по авторам, по объектам."""
        where, params = _filter_clauses(**filters)
        clause = _where(where)
        head = await self.pool.fetchrow(
            f"""
            SELECT COUNT(*) AS total, MAX(created_at) AS last_event_at
            FROM mydb.activity_events
            {clause}
            """,
            *params,
        )
        # Счётчики действий — без фильтра по действию, см. модель ответа.
        action_where, action_params = _filter_clauses(**{**filters, "action": None})
        actions = await self.pool.fetch(
            f"""
            SELECT action, COUNT(*) AS n
            FROM mydb.activity_events
            {_where(action_where)}
            GROUP BY action
            """,
            *action_params,
        )
        actors = await self.pool.fetch(
            f"""
            SELECT e.actor_user_id, e.actor_kind, e.actor_label,
                   COUNT(*) AS events,
                   MAX(e.created_at) AS last_event_at,
                   MAX(COALESCE(NULLIF(u.email, ''), u.username)) AS name
            FROM (SELECT actor_user_id, actor_kind, actor_label, created_at
                  FROM mydb.activity_events {clause}) e
            LEFT JOIN mydb.users u ON u.id = e.actor_user_id
            GROUP BY e.actor_user_id, e.actor_kind, e.actor_label
            ORDER BY events DESC, last_event_at DESC
            LIMIT ${len(params) + 1}
            """,
            *params,
            top_actors,
        )
        entities = await self.pool.fetch(
            f"""
            SELECT entity_type, COUNT(*) AS n
            FROM mydb.activity_events
            {clause}
            GROUP BY entity_type
            ORDER BY n DESC
            """,
            *params,
        )
        return {
            "total": int(head["total"]) if head else 0,
            "last_event_at": head["last_event_at"] if head else None,
            "actions": [dict(r) for r in actions],
            "actors": [dict(r) for r in actors],
            "entities": [dict(r) for r in entities],
        }

    async def count_job_events(self, company_id: int, job_id: str) -> dict[str, int]:
        """Сколько событий каждого вида записал прогон импорта.

        Сужено компанией: по ней есть индекс, а по `metadata` нет, и без
        компании запрос читал бы весь журнал.
        """
        rows = await self.pool.fetch(
            """
            SELECT action, COUNT(*) AS n
            FROM mydb.activity_events
            WHERE company_id = $1
              AND actor_label = 'catalog-importer'
              AND metadata->>'job_id' = $2
            GROUP BY action
            """,
            company_id,
            job_id,
        )
        return {row["action"]: int(row["n"]) for row in rows}

    async def delete_older_than(self, days: int, *, batch: int = 10_000) -> int:
        """Удалить события старше N суток пачками.

        Пачками, а не одним DELETE: на большой таблице один запрос держал бы
        блокировку и раздувал WAL, а журнал чистится фоном и никуда не спешит.
        """
        removed = 0
        while True:
            status = await self.pool.execute(
                """
                WITH old AS (
                    SELECT id FROM mydb.activity_events
                    WHERE created_at < now() - ($1 || ' days')::interval
                    LIMIT $2
                )
                DELETE FROM mydb.activity_events e
                USING old
                WHERE e.id = old.id
                """,
                str(days),
                batch,
            )
            # asyncpg отдаёт статус команды «DELETE n» — число затронутых строк.
            deleted = int(str(status).rsplit(" ", 1)[-1] or 0)
            removed += deleted
            # Неполная пачка означает, что старых строк больше нет.
            if deleted < batch:
                return removed

    async def resolve_actor_names(self, user_ids: list[int]) -> dict[int, str]:
        if not user_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT id, COALESCE(NULLIF(email, ''), username) AS name
            FROM mydb.users
            WHERE id = ANY($1::int[])
            """,
            user_ids,
        )
        return {row["id"]: row["name"] for row in rows}

    async def resolve_owner_names(
        self, company_ids: list[int], specialist_ids: list[int]
    ) -> tuple[dict[int, str], dict[int, str]]:
        """Имена компаний и специалистов.

        Удалённые не отфильтровываются: событие про удалённую компанию всё равно
        нужно читать, и «Компания #62» вместо названия — хуже, чем название
        профиля, которого больше нет.
        """
        companies: dict[int, str] = {}
        specialists: dict[int, str] = {}
        if company_ids:
            rows = await self.pool.fetch(
                "SELECT id, name FROM mydb.companies WHERE id = ANY($1::int[])",
                company_ids,
            )
            companies = {row["id"]: row["name"] for row in rows}
        if specialist_ids:
            rows = await self.pool.fetch(
                "SELECT id, full_name FROM mydb.specialists WHERE id = ANY($1::int[])",
                specialist_ids,
            )
            specialists = {row["id"]: row["full_name"] for row in rows}
        return companies, specialists

    async def resolve_entity_titles(
        self, refs: dict[str, list[int]]
    ) -> dict[tuple[str, int], str]:
        """Подписи объектов: один запрос на тип, встреченный на странице.

        Без них лента читается как «Товар #48123»: номер в журнале есть, а что это
        был за товар — только в таблице, которой к тому моменту может уже и не
        быть. Поэтому фильтра по `deleted_at` здесь тоже нет.

        Имя таблицы и выражение берутся из закрытого словаря в этом модуле, а не
        из параметра: запрос собирается форматированием, и подстановка снаружи
        была бы дырой.
        """
        titles: dict[tuple[str, int], str] = {}
        for entity_type, ids in refs.items():
            source = _ENTITY_TITLE_SOURCES.get(entity_type)
            if not source or not ids:
                continue
            table, column = source
            rows = await self.pool.fetch(
                f"SELECT id, {column} AS title FROM {table} WHERE id = ANY($1::int[])",
                ids,
            )
            for row in rows:
                if row["title"]:
                    titles[(entity_type, row["id"])] = str(row["title"])
        return titles
