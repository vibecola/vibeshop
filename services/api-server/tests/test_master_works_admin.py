"""Словарь работ мастеров: правка, принятие, сведение и удаление админом."""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError as PydanticValidationError

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.exceptions import AlreadyExistsError, NotFoundError, ValidationError
from app.models.master_works import AdminMasterWorkCreate, AdminMasterWorkUpdate
from app.services.master_works_admin import MasterWorksAdminService
from tests.route_list import flat_routes


def _work(**overrides) -> dict:
    return {
        "id": 40,
        "specialization_id": 5,
        "name": "Установка смесителя",
        "unit": "piece",
        "aliases": ["замена смесителя"],
        "is_canonical": True,
        "typical_price_from": None,
        "typical_price_to": None,
        "sort_order": 10,
        "masters_count": 0,
        "suggested_by_name": None,
        **overrides,
    }


def _service(works: dict[int, dict], *, taken: dict | None = None) -> MasterWorksAdminService:
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_work = AsyncMock(side_effect=lambda work_id: works.get(work_id))
    repo.key_taken = AsyncMock(return_value=taken)
    repo.is_master_specialization = AsyncMock(return_value=True)
    repo.specialist_ids = AsyncMock(return_value=[7, 8])
    repo.create_work = AsyncMock(return_value=40)
    repo.update_work = AsyncMock()
    repo.delete_work = AsyncMock(return_value=[7, 8])
    repo.merge_work = AsyncMock(return_value=[7])
    return MasterWorksAdminService(repo)


# --- Тело запроса ------------------------------------------------------------


def test_aliases_are_cleaned_and_deduped():
    body = AdminMasterWorkCreate(
        specialization_id=5,
        name="  Установка   смесителя ",
        unit="piece",
        aliases=["течёт кран", "  Течет  кран ", "", "поменять кран"],
    )
    assert body.name == "Установка смесителя"
    assert body.aliases == ["течёт кран", "поменять кран"]


def test_typical_price_to_needs_from():
    with pytest.raises(PydanticValidationError):
        AdminMasterWorkCreate(specialization_id=5, name="Работа", unit="piece", typical_price_to=900)


def test_canon_cannot_be_demoted():
    with pytest.raises(PydanticValidationError):
        AdminMasterWorkUpdate(is_canonical=False)


# --- Создание и правка ---------------------------------------------------------


@pytest.mark.asyncio
async def test_create_refuses_a_taken_name():
    service = _service({}, taken={"id": 41, "name": "Замена смесителя"})
    with pytest.raises(AlreadyExistsError):
        await service.create(
            AdminMasterWorkCreate(specialization_id=5, name="Замена смесителя", unit="piece")
        )
    service.repo.create_work.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_refuses_an_expert_specialization():
    service = _service({})
    service.repo.is_master_specialization = AsyncMock(return_value=False)
    with pytest.raises(ValidationError):
        await service.create(AdminMasterWorkCreate(specialization_id=1, name="Работа", unit="piece"))


@pytest.mark.asyncio
async def test_missing_work_is_not_found():
    with pytest.raises(NotFoundError):
        await _service({}).update(99, AdminMasterWorkUpdate(sort_order=5))


@pytest.mark.asyncio
async def test_accepting_a_raw_row_resyncs_its_masters():
    """Принятая формулировка попадает в work_ids документа — нужен ресинк."""
    service = _service({40: _work(is_canonical=False)})
    with patch("app.services.master_works_admin.ts_sync") as ts_sync:
        await service.update(40, AdminMasterWorkUpdate(is_canonical=True))
    assert service.repo.update_work.await_args.args == (40, {"is_canonical": True})
    ts_sync.fetch_and_upsert_specialists.assert_called_once_with(service.repo.pool, [7, 8])


@pytest.mark.asyncio
async def test_typical_price_alone_does_not_resync():
    """Типичная цена — подсказка мастеру, в документе её нет."""
    service = _service({40: _work()})
    with patch("app.services.master_works_admin.ts_sync") as ts_sync:
        await service.update(40, AdminMasterWorkUpdate(typical_price_from=400, typical_price_to=800))
    assert service.repo.update_work.await_args.args[1] == {
        "typical_price_from": 400,
        "typical_price_to": 800,
    }
    ts_sync.schedule.assert_not_called()


@pytest.mark.asyncio
async def test_typical_price_can_be_cleared():
    service = _service({40: _work(typical_price_from=400)})
    with patch("app.services.master_works_admin.ts_sync"):
        await service.update(40, AdminMasterWorkUpdate(typical_price_from=None, typical_price_to=None))
    assert service.repo.update_work.await_args.args[1] == {
        "typical_price_from": None,
        "typical_price_to": None,
    }


@pytest.mark.asyncio
async def test_alias_equal_to_own_name_is_dropped():
    service = _service({40: _work()})
    with patch("app.services.master_works_admin.ts_sync"):
        await service.update(
            40, AdminMasterWorkUpdate(aliases=["УСТАНОВКА  смесителя", "поменять кран"])
        )
    assert service.repo.update_work.await_args.args[1]["aliases"] == ["поменять кран"]


@pytest.mark.asyncio
async def test_alias_taken_by_another_work_is_refused():
    service = _service({40: _work()}, taken={"id": 41, "name": "Установка раковины"})
    with pytest.raises(AlreadyExistsError):
        await service.update(40, AdminMasterWorkUpdate(aliases=["установка мойки"]))
    service.repo.update_work.assert_not_awaited()


# --- Сведение и удаление --------------------------------------------------------


@pytest.mark.asyncio
async def test_merge_keeps_the_wording_as_an_alias():
    raw = _work(id=50, name="Поставить кран", aliases=[], is_canonical=False)
    service = _service({40: _work(), 50: raw})
    with (
        patch("app.services.master_works_admin.ts_sync") as ts_sync,
        patch("app.services.master_works_admin.record_user_activity", AsyncMock()) as journal,
    ):
        result = await service.merge(50, 40)

    assert service.repo.merge_work.await_args.args == (
        50,
        40,
        ["замена смесителя", "Поставить кран"],
    )
    assert result == {"ok": True, "affected_masters": 1}
    ts_sync.fetch_and_upsert_specialists.assert_called_once_with(service.repo.pool, [7])
    # Прайс мастера изменился не его рукой — событие в его истории.
    assert journal.await_args.kwargs["specialist_id"] == 7
    assert journal.await_args.kwargs["metadata"]["reason"] == "dictionary_work_merged"


@pytest.mark.asyncio
async def test_merge_does_not_duplicate_a_known_alias():
    raw = _work(id=50, name="ЗАМЕНА  смесителя", aliases=[], is_canonical=False)
    service = _service({40: _work(), 50: raw})
    with (
        patch("app.services.master_works_admin.ts_sync"),
        patch("app.services.master_works_admin.record_user_activity", AsyncMock()),
    ):
        await service.merge(50, 40)
    assert service.repo.merge_work.await_args.args[2] == ["замена смесителя"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source", "target"),
    [
        (40, 40),  # к самой себе
        (40, 50),  # к формулировке мастера, не к словарю
        (50, 60),  # в другую специализацию
    ],
)
async def test_merge_refusals(source, target):
    works = {
        40: _work(),
        50: _work(id=50, name="Поставить кран", is_canonical=False),
        60: _work(id=60, name="Установка розетки", specialization_id=6),
    }
    service = _service(works)
    with pytest.raises(ValidationError):
        await service.merge(source, target)
    service.repo.merge_work.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_reports_and_logs_affected_masters():
    service = _service({40: _work()})
    with (
        patch("app.services.master_works_admin.ts_sync") as ts_sync,
        patch("app.services.master_works_admin.record_user_activity", AsyncMock()) as journal,
    ):
        result = await service.delete(40)
    assert result == {"ok": True, "affected_masters": 2}
    ts_sync.fetch_and_upsert_specialists.assert_called_once_with(service.repo.pool, [7, 8])
    assert journal.await_count == 2


def test_admin_router_is_web_only():
    """Словарь правит только сайт: в /api/v1 и мобильной спецификации его нет."""
    from app.api_versions import build_v1, build_web

    def paths(router) -> set[str]:
        return {route.path for route in flat_routes(router.routes)}

    assert "/admin/master-works" in paths(build_web())
    assert "/admin/master-works" not in paths(build_v1())
