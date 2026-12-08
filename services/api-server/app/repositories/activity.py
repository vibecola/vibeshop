import json
from typing import Any

import asyncpg


class ActivityRepository:
    """Append-only запись событий журнала действий.

    Значения передаются явно, а не выбираются из `mydb.users`. Прежний
    `INSERT ... SELECT ... FROM mydb.users WHERE id = $1` работал как INNER
    JOIN: нет строки в users — вставляется ноль строк, ошибки нет, и событие
    машинного актора (импортёр, транскодер, фоновый цикл) терялось молча.
    Подзапросы ниже лишь ДОПОЛНЯЮТ то, чего вызывающий код не передал, и их
    пустой результат больше не отменяет запись.
    """

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def record_user_event(
        self,
        *,
        action: str,
        entity_type: str,
        entity_id: int | None = None,
        actor_user_id: int | None = None,
        company_id: int | None = None,
        specialist_id: int | None = None,
        actor_kind: str | None = None,
        actor_label: str | None = None,
        source: str = "web",
        metadata: dict[str, Any] | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> int | None:
        return await self.pool.fetchval(
            """
            INSERT INTO mydb.activity_events (
                actor_user_id,
                company_id,
                specialist_id,
                actor_kind,
                actor_label,
                action,
                entity_type,
                entity_id,
                source,
                metadata,
                ip,
                user_agent
            )
            VALUES (
                $1,
                -- Владелец объекта, если его передал сервис; иначе собственный
                -- профиль актора — так событие самообслуживания («компания
                -- правит свой товар») по-прежнему попадает в историю компании,
                -- не требуя параметра на каждом вызове.
                COALESCE($2, (
                    SELECT c.id FROM mydb.companies c
                    WHERE c.user_id = $1 AND c.deleted_at IS NULL
                    LIMIT 1
                )),
                COALESCE($3, (
                    SELECT s.id FROM mydb.specialists s
                    WHERE s.user_id = $1 AND s.deleted_at IS NULL
                    LIMIT 1
                )),
                -- Роль человека берётся из users; для машинного актора её там
                -- нет, поэтому последним стоит 'system', а не NULL: колонка
                -- NOT NULL, и ронять событие из-за подписи нельзя.
                COALESCE($4, (
                    SELECT u.user_type::text FROM mydb.users u WHERE u.id = $1
                ), 'system'),
                $5,
                $6,
                $7,
                $8,
                $9,
                -- Текстом, а не jsonb: пул регистрирует для jsonb кодек с
                -- json.dumps, и уже сериализованная строка кодировалась второй
                -- раз — metadata ложилась JSON-строкой, и SQL по её полям не
                -- находил ничего (миграция 173 чинит накопленное).
                $10::text::jsonb,
                $11,
                $12
            )
            RETURNING id
            """,
            actor_user_id,
            company_id,
            specialist_id,
            actor_kind,
            actor_label,
            action,
            entity_type,
            entity_id,
            source,
            json.dumps(metadata or {}, ensure_ascii=False),
            ip,
            user_agent,
        )

    async def record_events(self, events: list[dict[str, Any]]) -> None:
        """Пачка событий одним запросом.

        Для машинных событий, где их сразу много: батч импорта на двести строк
        это двести событий, и двести отдельных INSERT держали бы соединение
        дольше, чем сама запись товаров. Все значения передаются явно, без
        подстановок из `users` — человека за такими событиями нет.

        metadata едет массивом текста и разбирается в jsonb уже в SQL, по той же
        причине, что и в `record_user_event`: мимо кодека пула.
        """
        if not events:
            return
        def column(name: str) -> list[Any]:
            values = [event.get(name) for event in events]
            # StrEnum из словарей журнала asyncpg в text[] не примет.
            if name in _TEXT_COLUMNS:
                return [None if v is None else str(v) for v in values]
            return values

        values = [
            column(name)
            for name in (
                "actor_user_id", "company_id", "specialist_id", "actor_kind",
                "actor_label", "action", "entity_type", "entity_id", "source",
            )
        ]
        metadata = [json.dumps(e.get("metadata") or {}, ensure_ascii=False) for e in events]
        await self.pool.execute(
            """
            INSERT INTO mydb.activity_events (
                actor_user_id, company_id, specialist_id, actor_kind, actor_label,
                action, entity_type, entity_id, source, metadata
            )
            SELECT t.actor_user_id, t.company_id, t.specialist_id,
                   COALESCE(t.actor_kind, 'system'), t.actor_label,
                   t.action, t.entity_type, t.entity_id, t.source, t.metadata::jsonb
            FROM unnest(
                $1::int[], $2::int[], $3::int[], $4::text[], $5::text[],
                $6::text[], $7::text[], $8::int[], $9::text[], $10::text[]
            ) AS t(actor_user_id, company_id, specialist_id, actor_kind, actor_label,
                   action, entity_type, entity_id, source, metadata)
            """,
            *values,
            metadata,
        )


_TEXT_COLUMNS = frozenset({"actor_kind", "actor_label", "action", "entity_type", "source"})
