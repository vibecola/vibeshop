"""Валидация филиалов и телефонов компании (service-слой, repo замокан)."""
import os
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

os.environ.setdefault("JWT_SECRET_KEY", "test_secret")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token")

from app.services.companies import CompanyService


@pytest.fixture
def repo():
    r = AsyncMock()
    r.get_company_city_ids.return_value = {1, 2}
    r.get_company_branch_ids.return_value = {10}
    r.get_cities_with_branches.return_value = {1}
    r.count_branches.return_value = 0
    r.get_city_origin.return_value = {"lat": 55.75, "lon": 37.62}
    return r


@pytest.fixture
def service(repo):
    return CompanyService(repo)


BRANCH = {"name": None, "address": {"value": "ул. Ленина, 1", "lat": 55.0, "lon": 37.0}}


# --- Филиалы ---

@pytest.mark.asyncio
async def test_create_branch_does_not_ask_for_city(service, repo, monkeypatch):
    # Город выводится из координат в репозитории, сервис его не валидирует
    import app.typesense.sync as ts_sync

    monkeypatch.setattr(ts_sync, "fetch_and_upsert_company", AsyncMock())
    repo.create_branch.return_value = {"id": 10, "city_id": 1}
    result = await service.create_branch(1, BRANCH)
    assert result == {"id": 10, "city_id": 1}
    repo.create_branch.assert_awaited_once_with(1, BRANCH)
    repo.get_company_city_ids.assert_not_called()


@pytest.mark.asyncio
async def test_create_branch_company_not_found(service, repo):
    from app.exceptions import CompanyNotFound

    repo.create_branch.side_effect = CompanyNotFound("Компания не найдена")
    with pytest.raises(HTTPException) as e:
        await service.create_branch(999, BRANCH)
    assert e.value.status_code == 404


@pytest.mark.asyncio
async def test_create_branch_limit(service, repo):
    repo.count_branches.return_value = 50
    with pytest.raises(HTTPException) as e:
        await service.create_branch(1, BRANCH)
    assert e.value.status_code == 400


# --- Ближайшие точки ---

@pytest.mark.asyncio
async def test_nearby_branches_company_not_visible(service, repo):
    # Компания не видна публично (или не существует) -> 404, гео-запрос не идёт
    repo.get_by_id.return_value = None
    with pytest.raises(HTTPException) as e:
        await service.get_branches_nearby(1, 55.0, 37.0, 50000, 50)
    assert e.value.status_code == 404
    repo.get_branches_nearby.assert_not_called()


@pytest.mark.asyncio
async def test_nearby_branches_with_coords(service, repo):
    repo.get_by_id.return_value = {"id": 1}
    rows = [{"id": 10, "distance_km": 0.12}, {"id": 11, "distance_km": 0.9}]
    repo.get_branches_nearby.return_value = rows
    result = await service.get_branches_nearby(1, 55.0, 37.0, 50000, 50)
    assert result == rows
    repo.get_branches_nearby.assert_awaited_once_with(1, 55.0, 37.0, 50000, 50)


@pytest.mark.asyncio
async def test_nearby_branches_without_coords_returns_all(service, repo):
    # Без координат и без города -> все филиалы компании, гео-запрос не идёт
    repo.get_by_id.return_value = {"id": 1}
    all_branches = [{"id": 10}, {"id": 11}, {"id": 12}]
    repo.get_branches.return_value = all_branches
    result = await service.get_branches_nearby(1, None, None, 50000, 50)
    assert result == all_branches
    repo.get_branches.assert_awaited_once_with(1)
    repo.get_branches_nearby.assert_not_called()


@pytest.mark.asyncio
async def test_nearby_branches_by_city_uses_city_center_as_origin(service, repo):
    # Город вместо координат: origin = центр города, радиус — тот же, что прислал клиент
    repo.get_by_id.return_value = {"id": 1}
    rows = [{"id": 10, "distance_km": 12.3}]
    repo.get_branches_nearby.return_value = rows
    result = await service.get_branches_nearby(1, None, None, 25000, 50, city_id=7)
    assert result == rows
    repo.get_city_origin.assert_awaited_once_with(7)
    repo.get_branches_nearby.assert_awaited_once_with(1, 55.75, 37.62, 25000, 50)


@pytest.mark.asyncio
async def test_nearby_branches_unknown_city_rejected(service, repo):
    repo.get_by_id.return_value = {"id": 1}
    repo.get_city_origin.return_value = None
    with pytest.raises(HTTPException) as e:
        await service.get_branches_nearby(1, None, None, 50000, 50, city_id=99999)
    assert e.value.status_code == 400
    repo.get_branches_nearby.assert_not_called()


@pytest.mark.asyncio
async def test_nearby_branches_city_without_center_falls_back_to_all(service, repo):
    # Координаты города не заполнены -> ведём себя как «города не передали»
    repo.get_by_id.return_value = {"id": 1}
    repo.get_city_origin.return_value = {"lat": None, "lon": None}
    all_branches = [{"id": 10}, {"id": 11}]
    repo.get_branches.return_value = all_branches
    result = await service.get_branches_nearby(1, None, None, 50000, 50, city_id=7)
    assert result == all_branches
    repo.get_branches_nearby.assert_not_called()


@pytest.mark.asyncio
async def test_nearby_branches_coords_win_over_city(service, repo):
    # Координаты приоритетнее: get_city_origin вообще не запрашивается
    repo.get_by_id.return_value = {"id": 1}
    repo.get_branches_nearby.return_value = []
    await service.get_branches_nearby(1, 55.0, 37.0, 50000, 50, city_id=7)
    repo.get_city_origin.assert_not_called()
    repo.get_branches_nearby.assert_awaited_once_with(1, 55.0, 37.0, 50000, 50)


# --- Выключение is_nationwide ---

@pytest.mark.asyncio
async def test_disable_nationwide_allowed_with_cityless_branches(service, repo, monkeypatch):
    # Филиал без города больше не блокирует сохранение профиля
    import app.typesense.sync as ts_sync

    from app.models import CompanyUpdate

    monkeypatch.setattr(ts_sync, "fetch_and_upsert_company", AsyncMock())
    monkeypatch.setattr(service, "_full_response", AsyncMock(return_value={"id": 1}))
    repo.get_by_id.return_value = {"id": 1}

    result = await service.update_company(
        1,
        CompanyUpdate(is_nationwide=False),
        {"id": 10, "user_type": "company"},
    )
    assert result == {"id": 1}
    repo.update.assert_awaited_once()


# --- Телефоны ---

@pytest.mark.asyncio
async def test_replace_phones_limit(service):
    phones = [{"value": f"+7900000{i:04d}"} for i in range(31)]
    with pytest.raises(HTTPException) as e:
        await service.replace_phones(1, phones)
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_replace_phones_both_levels_rejected(service):
    with pytest.raises(HTTPException) as e:
        await service.replace_phones(1, [{"value": "+79000000000", "branch_id": 10, "city_id": 2}])
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_replace_phones_foreign_branch_rejected(service):
    with pytest.raises(HTTPException) as e:
        await service.replace_phones(1, [{"value": "+79000000000", "branch_id": 777}])
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_replace_phones_city_not_in_company_cities(service):
    with pytest.raises(HTTPException) as e:
        await service.replace_phones(1, [{"value": "+79000000000", "city_id": 99}])
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_replace_phones_city_with_branches_rejected(service):
    # Город 1 содержит филиалы — городской номер запрещён
    with pytest.raises(HTTPException) as e:
        await service.replace_phones(1, [{"value": "+79000000000", "city_id": 1}])
    assert e.value.status_code == 400


@pytest.mark.asyncio
async def test_replace_phones_ok(service, repo):
    phones = [
        {"value": "+79000000000", "name": "Отдел продаж", "branch_id": 10},
        {"value": "+79000000001", "city_id": 2},  # город 2 без филиалов
        {"value": "+79000000002"},  # уровень компании
    ]
    repo.replace_phones.return_value = phones
    result = await service.replace_phones(1, phones)
    assert result == phones
    repo.replace_phones.assert_awaited_once_with(1, phones)


@pytest.mark.asyncio
async def test_replace_phones_race_conflict_maps_to_400(service, repo):
    from app.exceptions import CompanyPhoneConflict

    repo.replace_phones.side_effect = CompanyPhoneConflict(
        "В городе есть филиалы — привяжите номер к филиалу"
    )
    with pytest.raises(HTTPException) as e:
        await service.replace_phones(1, [{"value": "+79000000000", "city_id": 2}])
    assert e.value.status_code == 400
