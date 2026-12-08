import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models import UserLogin
from app.models.activity import ActivityAction, ActivityActorKind, ActivityEntity, ActivitySource
from app.repositories.activity import ActivityRepository
from app.services.activity import record_user_activity, resolve_source
from app.services.users import UserService
from app.utils import request_context
from app.utils.activity_diff import build_changes, normalize_value


@pytest.mark.asyncio
async def test_record_user_event_passes_owner_and_actor_explicitly():
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=42)
    repo = ActivityRepository(pool)

    event_id = await repo.record_user_event(
        actor_user_id=7,
        action="updated",
        entity_type="product",
        entity_id=11,
        company_id=3,
        specialist_id=None,
        source="company",
        metadata={"fields": ["name", "price"]},
        ip="127.0.0.1",
        user_agent="pytest",
    )

    assert event_id == 42
    sql, *params = pool.fetchval.await_args.args
    assert "INSERT INTO mydb.activity_events" in sql
    assert params[:3] == [7, 3, None]
    assert params[5:9] == ["updated", "product", 11, "company"]
    assert json.loads(params[9]) == {"fields": ["name", "price"]}
    assert params[10:] == ["127.0.0.1", "pytest"]


@pytest.mark.asyncio
async def test_record_user_event_survives_actor_without_users_row():
    """Машинный актор. Прежний INSERT ... SELECT ... FROM users вёл себя как
    INNER JOIN и вставлял ноль строк, не сообщая об этом."""
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=99)
    repo = ActivityRepository(pool)

    event_id = await repo.record_user_event(
        actor_user_id=None,
        action=ActivityAction.IMPORT_FINISHED,
        entity_type=ActivityEntity.IMPORT,
        actor_kind=ActivityActorKind.SERVICE,
        actor_label="catalog-importer",
        company_id=62,
        source=ActivitySource.IMPORT,
    )

    assert event_id == 99
    sql, *params = pool.fetchval.await_args.args
    # Запись не выбирается из users: подзапросы только дополняют переданное,
    # а роль машинного актора подпирается константой, иначе NOT NULL упадёт.
    assert "INSERT INTO mydb.activity_events" in sql
    assert "VALUES (" in sql
    assert "'system'" in sql
    assert params[0] is None
    assert params[3:5] == ["service", "catalog-importer"]


@pytest.mark.asyncio
async def test_record_user_activity_is_best_effort():
    pool = MagicMock()
    with patch(
        "app.services.activity.ActivityRepository.record_user_event",
        new=AsyncMock(side_effect=RuntimeError("database unavailable")),
    ):
        await record_user_activity(
            pool,
            actor_user_id=7,
            action=ActivityAction.LOGGED_IN,
            entity_type=ActivityEntity.ACCOUNT,
        )


@pytest.mark.asyncio
async def test_record_user_activity_takes_client_and_source_from_context():
    pool = MagicMock()
    request_context.set_actor({"id": 7, "user_type": "admin"})
    request_context.set_client("203.0.113.9", "Mozilla/5.0")
    try:
        with patch(
            "app.services.activity.ActivityRepository.record_user_event",
            new=AsyncMock(return_value=1),
        ) as write:
            await record_user_activity(
                pool,
                actor_user_id=7,
                action=ActivityAction.VERIFIED,
                entity_type=ActivityEntity.COMPANY,
                entity_id=42,
                company_id=42,
            )
    finally:
        request_context.set_actor(None)
        request_context.set_client(None, None)

    kwargs = write.await_args.kwargs
    assert kwargs["source"] == "admin"
    assert kwargs["ip"] == "203.0.113.9"
    assert kwargs["user_agent"] == "Mozilla/5.0"


def test_set_client_truncates_long_user_agent():
    request_context.set_client("127.0.0.1", "U" * 900)
    try:
        _, user_agent = request_context.get_client()
    finally:
        request_context.set_client(None, None)
    assert len(user_agent) == 512


def test_resolve_source_without_request_is_system_not_web():
    """Вне запроса источник — фон. `web` соврал бы про человека в браузере."""
    request_context.set_actor(None)
    assert resolve_source(None, None) == "system"
    assert resolve_source(None, ActivityActorKind.INTERNAL) == "internal"
    assert resolve_source(ActivitySource.IMPORT, ActivityActorKind.SERVICE) == "import"


@pytest.mark.asyncio
async def test_web_login_records_activity_after_session_creation():
    user = {
        "id": 7,
        "username": "company@example.com",
        "email": "company@example.com",
        "password_hash": "hash",
        "user_type": "company",
        "company_id": 3,
    }
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_username_or_email = AsyncMock(return_value=user)
    session_service = MagicMock()
    session_service.create_session_pair = AsyncMock(return_value=("access", "refresh"))

    with (
        patch(
            "app.services.users.security.verify_password_async",
            new=AsyncMock(return_value=True),
        ),
        patch("app.services.users.security.ph") as password_hasher,
        patch("app.services.users.record_user_activity", new=AsyncMock()) as activity,
    ):
        password_hasher.check_needs_rehash.return_value = False
        tokens = await UserService(repo).authenticate_user(
            UserLogin(username="company@example.com", password="password123"),
            ip="127.0.0.1",
            user_agent="pytest",
            session_service=session_service,
        )

    assert tokens == ("access", "refresh")
    activity.assert_awaited_once()
    assert activity.await_args.kwargs["action"] == "logged_in"
    assert activity.await_args.kwargs["company_id"] == 3


# --- Диффы ---


def test_build_changes_without_before_lists_fields_only():
    metadata = build_changes(
        {"name": "Диван", "is_published": True}, entity=ActivityEntity.PRODUCT
    )
    assert metadata == {"fields": ["is_published", "name"]}


def test_build_changes_records_before_after_for_allowlisted_fields_only():
    before = {"name": "Диван", "price": Decimal("10000.00"), "is_published": True}
    after = {"name": "Диван угловой", "price": Decimal("12000.00"), "is_published": False}

    metadata = build_changes(after, entity=ActivityEntity.PRODUCT, before=before)

    assert metadata["fields"] == ["is_published", "name", "price"]
    assert metadata["changes"] == {
        "is_published": [True, False],
        "price": [10000.0, 12000.0],
    }
    # Название в белый список товара не входит: в changes его нет, но в fields есть
    assert "name" not in metadata["changes"]


def test_build_changes_ignores_fields_resent_unchanged():
    """Форма присылает все поля. Сохранение без правок не должно выглядеть
    правкой, а Decimal('10.00') из БД против 10.0 из запроса — изменением."""
    before = {"price": Decimal("10.00"), "quantity": 5}
    metadata = build_changes(
        {"price": 10.0, "quantity": 5}, entity=ActivityEntity.PRODUCT, before=before
    )
    assert metadata == {"fields": []}


def test_build_changes_truncates_long_values_and_keeps_extra():
    before = {"status": "queued"}
    metadata = build_changes(
        {"status": "x" * 500},
        entity=ActivityEntity.VIDEO_POST,
        before=before,
        extra={"attempts": 2},
    )
    assert metadata["changes"]["status"][1].endswith("…")
    assert len(metadata["changes"]["status"][1]) == 201
    assert metadata["attempts"] == 2


def test_build_changes_treats_settings_as_fully_tracked():
    """У настройки нет содержимого, которому можно утечь, — значимо каждое поле."""
    metadata = build_changes(
        {"topup_enabled": False, "topup_min_kopecks": 50000},
        entity=ActivityEntity.SETTINGS,
        before={"topup_enabled": True, "topup_min_kopecks": 10000},
    )
    assert metadata["changes"] == {
        "topup_enabled": [True, False],
        "topup_min_kopecks": [10000, 50000],
    }


def test_normalize_value_collapses_long_collections():
    assert normalize_value(list(range(30))) == "30 элем."
    assert normalize_value([1, 2, 3]) == [1, 2, 3]


# --- Конвенция вызовов ---


def _activity_call_blocks() -> list[tuple[Path, str]]:
    blocks: list[tuple[Path, str]] = []
    for path in Path("app").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        start = 0
        while True:
            start = text.find("record_user_activity(", start)
            if start == -1:
                break
            depth, i = 0, text.index("(", start)
            for i in range(i, len(text)):
                if text[i] == "(":
                    depth += 1
                elif text[i] == ")":
                    depth -= 1
                    if depth == 0:
                        break
            blocks.append((path, text[start:i]))
            start = i
    return blocks


def test_activity_calls_use_closed_dictionaries_not_string_literals():
    """Строковый литерал в action/entity_type — опечатка, которую никто не
    заметит: событие запишется и не найдётся ни одним фильтром ленты."""
    offenders = [
        str(path)
        for path, block in _activity_call_blocks()
        if 'action="' in block or "entity_type=\"" in block
    ]
    assert not offenders, f"Строковые литералы вместо словарей: {offenders}"


def test_activity_call_blocks_are_actually_found():
    """Страховка от тихо сломавшегося поиска: если блоков нет, предыдущий тест
    проходит всегда и ничего не проверяет."""
    assert len(_activity_call_blocks()) >= 16
