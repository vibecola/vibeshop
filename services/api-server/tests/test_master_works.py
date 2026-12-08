"""Прайс мастера: тело запроса, группировка, права, документ индекса."""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError as PydanticValidationError

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.exceptions import ForbiddenError, SpecialistNotFound
from app.models.master_works import (
    MAX_WORKS,
    UNIT_TITLES,
    MasterWorkInput,
    MasterWorksReplace,
    WorkUnit,
)
from app.services.master_works import MasterWorksService, group_works
from app.typesense.indexer import specialist_to_doc

# --- Тело запроса ------------------------------------------------------------


def test_every_unit_has_a_label():
    """Единица без подписи ушла бы клиенту пустой строкой после цены."""
    assert set(UNIT_TITLES) == set(WorkUnit)


def test_row_needs_a_work_or_a_name():
    with pytest.raises(PydanticValidationError):
        MasterWorkInput(specialization_id=1)


def test_row_cannot_carry_both():
    with pytest.raises(PydanticValidationError):
        MasterWorkInput(specialization_id=1, work_id=5, name="Установка смесителя")


def test_name_is_collapsed():
    row = MasterWorkInput(specialization_id=1, name="  Фартук   на кухне ")
    assert row.name == "Фартук на кухне"


def test_blank_name_is_not_a_name():
    with pytest.raises(PydanticValidationError):
        MasterWorkInput(specialization_id=1, name="   ")


def test_price_to_needs_price_from():
    with pytest.raises(PydanticValidationError):
        MasterWorkInput(specialization_id=1, work_id=5, price_to=900)


def test_price_to_below_price_from_is_refused():
    with pytest.raises(PydanticValidationError):
        MasterWorkInput(specialization_id=1, work_id=5, price_from=900, price_to=500)


def test_work_without_price_is_fine():
    """Строка без цены значит «делаю такую работу» и попадает в поиск."""
    row = MasterWorkInput(specialization_id=1, work_id=5)
    assert row.price_from is None and row.price_to is None


def test_price_list_is_capped():
    rows = [{"specialization_id": 1, "work_id": index + 1} for index in range(MAX_WORKS + 1)]
    with pytest.raises(PydanticValidationError):
        MasterWorksReplace(items=rows)


# --- Группировка ---------------------------------------------------------------

SPECIALIZATIONS = [{"id": 7, "name": "Плиточник"}, {"id": 5, "name": "Сантехник"}]
ROWS = [
    {
        "work_id": 40,
        "specialization_id": 7,
        "name": "Укладка плитки на пол",
        "unit": "sqm",
        "is_canonical": True,
        "price_from": 1200,
        "price_to": 1800,
        "typical_price_from": 1000,
        "typical_price_to": 2000,
        "position": 0,
    },
]


def test_cabinet_gets_empty_groups_and_typical_prices():
    groups = group_works(SPECIALIZATIONS, ROWS, private=True)
    assert [group["specialization_name"] for group in groups] == ["Плиточник", "Сантехник"]
    assert groups[1]["items"] == []
    item = groups[0]["items"][0]
    assert item["unit_label"] == "за м²"
    assert item["typical_price_from"] == 1000


def test_client_gets_neither():
    groups = group_works(SPECIALIZATIONS, ROWS, private=False)
    assert [group["specialization_name"] for group in groups] == ["Плиточник"]
    item = groups[0]["items"][0]
    assert item["typical_price_from"] is None and item["typical_price_to"] is None
    assert (item["price_from"], item["price_to"]) == (1200, 1800)


# --- Сервис ------------------------------------------------------------------


def _service(specialist: dict | None) -> MasterWorksService:
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.replace_specialist_works = AsyncMock(return_value=2)
    repo.list_specializations = AsyncMock(return_value=SPECIALIZATIONS)
    repo.list_specialist_works = AsyncMock(return_value=ROWS)
    repo.suggest = AsyncMock(return_value=[])
    specialists = MagicMock()
    specialists.get_by_user_id = AsyncMock(return_value=specialist)
    return MasterWorksService(repo, specialists)


@pytest.mark.asyncio
async def test_expert_has_no_price_list():
    service = _service({"id": 10, "role": "expert"})
    with pytest.raises(ForbiddenError):
        await service.get_my_works(1)
    with pytest.raises(ForbiddenError):
        await service.replace_my_works(1, MasterWorksReplace(items=[]))
    service.repo.replace_specialist_works.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_profile_is_not_found():
    with pytest.raises(SpecialistNotFound):
        await _service(None).get_my_works(1)


@pytest.mark.asyncio
async def test_replace_resyncs_the_document_and_logs_the_set():
    service = _service({"id": 10, "role": "master"})
    body = MasterWorksReplace(
        items=[
            {"specialization_id": 7, "work_id": 40, "price_from": 1200},
            {"specialization_id": 7, "name": "Фартук на кухне под ключ", "unit": "object"},
        ]
    )
    with (
        patch("app.services.master_works.record_user_activity", AsyncMock()) as journal,
        patch("app.services.master_works.ts_sync") as ts_sync,
    ):
        result = await service.replace_my_works(1, body)

    sent = service.repo.replace_specialist_works.await_args.args
    assert sent[0] == 10
    assert sent[1][1]["name"] == "Фартук на кухне под ключ"
    ts_sync.schedule.assert_called_once()
    assert journal.await_args.kwargs["metadata"] == {
        "fields": ["works"],
        "works_count": 2,
        "priced_count": 1,
    }
    assert [unit["value"] for unit in result["units"]] == [unit.value for unit in WorkUnit]


# --- Индекс ------------------------------------------------------------------


def test_document_carries_works_for_search():
    doc = specialist_to_doc(
        {
            "id": 1,
            "is_active": True,
            "role": "master",
            "works_text": "Установка смесителя\nпротекает кран",
            "work_ids": [40, 41],
            "priced_works_count": 3,
        },
        [],
    )
    assert doc["works_text"] == "Установка смесителя\nпротекает кран"
    assert doc["work_ids"] == [40, 41]
    assert doc["priced_works_count"] == 3


def test_document_without_works_has_a_zero_count():
    doc = specialist_to_doc({"id": 1, "is_active": True, "role": "master"}, [])
    assert "works_text" not in doc and "work_ids" not in doc
    assert doc["priced_works_count"] == 0


def test_sync_and_reindex_share_the_works_fragment():
    import app.typesense.reindex as reindex
    import app.typesense.sync as sync

    for query in (sync._SPECIALIST_QUERY, reindex._SPECIALISTS_QUERY):
        assert sync._SPECIALIST_WORKS_SQL in query
