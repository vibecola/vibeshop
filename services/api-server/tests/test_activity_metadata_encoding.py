"""metadata журнала хранится объектом, а не JSON-строкой внутри jsonb.

Пул api-server регистрирует для jsonb кодек с `json.dumps` (`app/database.py`).
Запись передавала туда уже сериализованную строку, кодек сериализовал её ещё
раз, и с миграции 143 каждое событие лежало строкой: `"{\"fields\": ...}"`.
Экран этого не видел — чтение разбирает строку повторно, — а любой SQL по
содержимому (`metadata->>'job_id'`) не находил ничего. Так терялся итог задачи
импорта при фильтре «все изменения этой задачи».
"""
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.activity import ActivityRepository

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "migrations"
    / "173_activity_events_metadata_objects.sql"
)


@pytest.mark.asyncio
async def test_single_event_bypasses_the_jsonb_codec():
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=1)

    await ActivityRepository(pool).record_user_event(
        action="updated", entity_type="product", metadata={"job_id": "x"}
    )

    sql = " ".join(pool.fetchval.await_args.args[0].split())
    # Параметр объявлен текстом: кодек jsonb к нему не применяется, и JSON
    # разбирает сам Postgres.
    assert "$10::text::jsonb" in sql


@pytest.mark.asyncio
async def test_batch_bypasses_the_jsonb_codec_too():
    pool = MagicMock()
    pool.execute = AsyncMock()

    await ActivityRepository(pool).record_events([{"action": "updated", "metadata": {}}])

    sql = " ".join(pool.execute.await_args.args[0].split())
    assert "$10::text[]" in sql
    assert "t.metadata::jsonb" in sql


def test_migration_turns_stored_strings_back_into_objects():
    sql = MIGRATION.read_text(encoding="utf-8")
    normalized = " ".join(sql.split())

    assert "jsonb_typeof(metadata) = 'string'" in normalized
    # #>> '{}' достаёт текст строки без кавычек; ::jsonb разбирает его объектом.
    assert "(metadata #>> '{}')::jsonb" in normalized
