"""Контакты сотрудников компании (комплектация): изоляция, лимит, дубли по телефону, допуск."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.exceptions import CompanyNotFound
from app.models.procurement import CompanyContactInput
from app.services.procurement_contacts import ProcurementContactsService, phone_key

pytestmark = pytest.mark.asyncio

USER = {"id": 20, "user_type": "company", "company_id": 5}
ROW = {"id": 1, "name": "Иван", "phone": "+7 900 111-22-33"}


@pytest.fixture
def repo():
    r = MagicMock()
    for name in "list_contacts find_by_phone insert update delete".split():
        setattr(r, name, AsyncMock())
    r.list_contacts.return_value = [dict(ROW)]
    r.find_by_phone.return_value = None
    r.insert.return_value = dict(ROW)
    r.update.return_value = dict(ROW)
    r.delete.return_value = True
    return r


@pytest.fixture
def companies():
    return MagicMock(get_id_by_user_id=AsyncMock(return_value=5))


@pytest.fixture
def service(repo, companies):
    return ProcurementContactsService(MagicMock(), repo, companies)


def _body(**over) -> CompanyContactInput:
    return CompanyContactInput(**{"name": "  Иван ", "phone": " +7 900 111-22-33 ", **over})


def test_phone_key_ignores_spaces_dashes_parentheses():
    assert phone_key("+7 (900) 111-22-33") == "+79001112233"


async def test_contacts_crud_scoped_to_company(service, repo):
    assert [c.id for c in await service.list_contacts(USER)] == [1]
    repo.list_contacts.assert_awaited_once_with(5)

    contact, created = await service.create(USER, _body())
    assert created is True and contact.name == "Иван"
    repo.insert.assert_awaited_once_with(5, "Иван", "+7 900 111-22-33")

    await service.update(USER, 1, _body(name="Пётр"))
    repo.update.assert_awaited_once_with(5, 1, "Пётр", "+7 900 111-22-33")

    await service.delete(USER, 1)
    repo.delete.assert_awaited_once_with(5, 1)


async def test_foreign_contact_is_404(service, repo):
    repo.update.return_value = None
    repo.delete.return_value = False
    for call in (service.update(USER, 9, _body()), service.delete(USER, 9)):
        with pytest.raises(HTTPException) as exc:
            await call
        assert exc.value.status_code == 404 and exc.value.detail == "Контакт не найден"


async def test_contacts_limit_50(service, repo):
    repo.insert.return_value = None
    with pytest.raises(HTTPException) as exc:
        await service.create(USER, _body())
    assert exc.value.status_code == 409 and exc.value.detail == "Не больше 50 контактов"


async def test_same_phone_returns_existing(service, repo):
    repo.find_by_phone.return_value = dict(ROW)
    contact, created = await service.create(USER, _body(phone="+7(900)111 22 33"))
    assert created is False and contact.id == 1
    repo.find_by_phone.assert_awaited_once_with(5, "+79001112233")
    repo.insert.assert_not_awaited()


async def test_patch_to_phone_of_another_contact_is_409(service, repo):
    repo.find_by_phone.return_value = {"id": 2, "name": "Анна", "phone": "+7 900 111-22-33"}
    with pytest.raises(HTTPException) as exc:
        await service.update(USER, 1, _body())
    assert exc.value.status_code == 409 and exc.value.detail == "Такой номер уже есть в контактах"
    repo.find_by_phone.assert_awaited_once_with(5, "+79001112233", exclude_id=1)
    repo.update.assert_not_awaited()


async def test_company_access_required(service, companies):
    with pytest.raises(HTTPException) as exc:
        await service.list_contacts({"id": 1, "user_type": "specialist"})
    assert exc.value.status_code == 403

    companies.get_id_by_user_id.side_effect = CompanyNotFound("нет")
    with pytest.raises(HTTPException) as exc:
        await service.list_contacts({"id": 1, "user_type": "company"})
    assert exc.value.status_code == 403


def test_input_strips_and_bounds():
    assert _body().name == "Иван"
    with pytest.raises(ValueError):
        _body(name="   ")
    with pytest.raises(ValueError):
        _body(phone="1" * 33)
