"""Матрица уведомлений аккаунта: mydb.notification_settings (user_id, event, channel)."""

import asyncpg

from app.models.notification_settings import DEFAULT_ENABLED, NotificationEvent


class UnknownNotificationEvent(ValueError):
    """Событие не из NotificationEvent: ошибка в нашем коде, снаружи сюда такое не доходит."""


def _default_for(event: str) -> bool:
    if event not in DEFAULT_ENABLED:  # StrEnum хешируется как своя строка
        raise UnknownNotificationEvent(f"Неизвестное событие уведомлений: {event}")
    return DEFAULT_ENABLED[NotificationEvent(event)]


def matrix_cell_sql(user_sql: str, event_sql: str, channel_sql: str, default_sql: str) -> str:
    """Значение ячейки матрицы как выражение SQL: нет строки — значение по умолчанию."""
    return f"""COALESCE((SELECT ns.enabled FROM mydb.notification_settings ns
        WHERE ns.user_id = {user_sql} AND ns.event = {event_sql} AND ns.channel = {channel_sql}), {default_sql})"""


def new_order_cell_sql(user_sql: str, channel: str) -> str:
    """Ячейка `new_order` по каналу. `channel` — литерал из кода, не значение из запроса."""
    default = "true" if DEFAULT_ENABLED[NotificationEvent.NEW_ORDER] else "false"
    return matrix_cell_sql(user_sql, f"'{NotificationEvent.NEW_ORDER.value}'", f"'{channel}'", default)


class NotificationSettingsRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def saved_cells(self, user_id: int) -> dict[tuple[str, str], bool]:
        """Все сохранённые ячейки; отсутствующие сервис берёт из DEFAULT_ENABLED."""
        rows = await self.pool.fetch(
            "SELECT event, channel, enabled FROM mydb.notification_settings WHERE user_id = $1", user_id
        )
        return {(r["event"], r["channel"]): r["enabled"] for r in rows}

    async def set_cell(self, user_id: int, event: str, channel: str, enabled: bool) -> None:
        await self.pool.execute(
            """
            INSERT INTO mydb.notification_settings (user_id, event, channel, enabled)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (user_id, event, channel)
            DO UPDATE SET enabled = EXCLUDED.enabled, updated_at = now()
            """,
            user_id,
            event,
            channel,
            enabled,
        )

    async def is_enabled(self, user_id: int, event: str, channel: str) -> bool:
        return bool(
            await self.pool.fetchval(
                f"SELECT {matrix_cell_sql('$1', '$2', '$3', '$4::boolean')}",
                user_id,
                event,
                channel,
                _default_for(event),
            )
        )

    async def enabled_channels(self, user_ids: list[int], event: str) -> dict[int, tuple[bool, bool]]:
        """`(push, email)` для каждого из user_ids одним запросом; нет строки → значение по умолчанию."""
        if not user_ids:
            return {}
        rows = await self.pool.fetch(
            f"""
            SELECT u AS user_id,
                   {matrix_cell_sql("u", "$2", "'push'", "$3::boolean")} AS push,
                   {matrix_cell_sql("u", "$2", "'email'", "$3::boolean")} AS email
              FROM unnest($1::int[]) AS u
            """,
            user_ids,
            event,
            _default_for(event),
        )
        return {r["user_id"]: (r["push"], r["email"]) for r in rows}
