"""Услуги компании: валидация тела, фото, права роутера, сервис (repo замокан)."""
import os
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import pytest
from fastapi import HTTPException

os.environ.setdefault("JWT_SECRET_KEY", "test_secret")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token")

from app.config import settings
from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.models.company_services import (
    SERVICE_KIND_TITLES,
    SERVICE_PRICE_TYPE_TITLES,
    SERVICE_UNIT_TITLES,
    CompanyServiceIn,
    service_price_label,
)
from app.repositories.company_services import ServiceLimitReached, ServiceNameTaken
from app.services.company_services import CompanyServicesService, _check_images
from app.utils import security

SERVICE_ROW = {
    "id": 1, "company_id": 5, "kind": "measurement", "name": "Выезд дизайнера",
    "description": None, "price_type": "free", "price_rub": None, "unit": None,
    "price_note": "при заказе от 30 000 ₽", "images": [], "duration": "1 час",
    "lead_time": None, "area": None, "warranty_months": None,
    "included": ["Замер окон"], "steps": [], "is_published": False,
    "city_ids": None, "is_online": False,
    "position": 0, "created_at": "2026-09-25T10:00:00Z", "updated_at": "2026-09-25T10:00:00Z",
}


def _image(sha: str = "a" * 64) -> dict:
    base = f"{settings.S3_PUBLIC_BASE}/company-services/{sha}"
    return {"url": f"{base}.jpg", "thumbnail_url": f"{base}_thumb512.webp"}


# --- Модель ---

def test_free_service_drops_price_and_unit():
    item = CompanyServiceIn(name=" Выезд ", price_type="free", price_rub=500, unit="visit")
    assert item.name == "Выезд"
    assert item.price_rub is None and item.unit is None


def test_priced_service_requires_price():
    with pytest.raises(ValueError):
        CompanyServiceIn(name="Замер", price_type="from")


def test_blank_name_rejected():
    with pytest.raises(ValueError):
        CompanyServiceIn(name="   ", price_type="on_request")


def test_blank_texts_become_null():
    item = CompanyServiceIn(
        name="Замер", description="  ", price_note=" ", duration="", area="  ",
        price_type="on_request",
    )
    assert item.description is None and item.price_note is None
    assert item.duration is None and item.area is None


def test_empty_list_items_are_dropped():
    item = CompanyServiceIn(
        name="Замер", price_type="free", included=["Замер окон", "  ", ""], steps=["", "Выезд"]
    )
    assert item.included == ["Замер окон"]
    assert item.steps == ["Выезд"]


def test_list_limits():
    with pytest.raises(ValueError):
        CompanyServiceIn(name="Замер", price_type="free", included=[f"п{i}" for i in range(11)])
    with pytest.raises(ValueError):
        CompanyServiceIn(name="Замер", price_type="free", steps=["шаг" * 30])


def test_warranty_bounds():
    assert CompanyServiceIn(name="Монтаж", price_type="free", warranty_months=24).warranty_months == 24
    with pytest.raises(ValueError):
        CompanyServiceIn(name="Монтаж", price_type="free", warranty_months=0)
    with pytest.raises(ValueError):
        CompanyServiceIn(name="Монтаж", price_type="free", warranty_months=121)


def test_photo_limit():
    with pytest.raises(ValueError):
        CompanyServiceIn(
            name="Пошив", price_type="free", images=[_image(f"{i:064d}") for i in range(9)]
        )


def test_price_label_rules():
    assert service_price_label("free", None, None) == "Бесплатно"
    assert service_price_label("on_request", None, None) == "Цена по запросу"
    assert service_price_label("fixed", 3000, None) == "3 000 ₽"
    assert service_price_label("from", 1500, "visit") == "от 1 500 ₽ за выезд"


def test_titles_cover_every_enum_value():
    from app.models.company_services import SERVICE_KIND_HINTS, ServiceKind, ServicePriceType, ServiceUnit

    assert set(SERVICE_KIND_TITLES) == set(ServiceKind)
    assert set(SERVICE_KIND_HINTS) == set(ServiceKind)
    assert set(SERVICE_PRICE_TYPE_TITLES) == set(ServicePriceType)
    assert set(SERVICE_UNIT_TITLES) == set(ServiceUnit)


# --- Адреса фото ---

def test_own_images_pass():
    _check_images([_image("a" * 64), _image("b" * 64)])


def test_foreign_host_rejected():
    with pytest.raises(HTTPException) as e:
        _check_images([{"url": "https://evil.example/x.jpg", "thumbnail_url": "https://evil.example/x.webp"}])
    assert e.value.status_code == 422


def test_other_bucket_folder_rejected():
    base = f"{settings.S3_PUBLIC_BASE}/products/{'a' * 64}"
    with pytest.raises(HTTPException):
        _check_images([{"url": f"{base}.jpg", "thumbnail_url": f"{base}_thumb512.webp"}])


def test_thumbnail_of_another_photo_rejected():
    with pytest.raises(HTTPException):
        _check_images([{"url": _image("a" * 64)["url"], "thumbnail_url": _image("b" * 64)["thumbnail_url"]}])


def test_same_photo_twice_rejected():
    with pytest.raises(HTTPException):
        _check_images([_image(), _image()])


# --- Сервис ---

@pytest.fixture
def repo():
    r = AsyncMock()
    r.pool = MagicMock()
    r.create.return_value = SERVICE_ROW
    r.get_one.return_value = SERVICE_ROW
    r.update.return_value = SERVICE_ROW
    r.delete.return_value = SERVICE_ROW
    return r


@pytest.fixture
def quiet():
    with (
        patch("app.services.company_services.record_user_activity", new_callable=AsyncMock) as record,
        patch("app.services.company_services._resync_company") as resync,
    ):
        yield record, resync


@pytest.mark.asyncio
async def test_create_writes_journal_and_resyncs(repo, quiet):
    record, resync = quiet
    service = CompanyServicesService(repo)
    data = CompanyServiceIn(
        name="Замер", kind="measurement", price_type="from", price_rub=1500, unit="visit",
        images=[_image()], included=["Замер окон"],
    )
    result = await service.create_service(5, data)

    assert result == SERVICE_ROW
    company_id, payload, limit = repo.create.await_args.args
    assert company_id == 5 and limit == 20
    assert payload["images"] == [_image()]
    assert payload["included"] == ["Замер окон"]
    assert record.await_args.kwargs["entity_type"] == "company_service"
    assert record.await_args.kwargs["company_id"] == 5
    resync.assert_called_once_with(repo.pool, 5)


@pytest.mark.asyncio
async def test_create_rejects_foreign_images_before_writing(repo, quiet):
    service = CompanyServicesService(repo)
    data = CompanyServiceIn(
        name="Замер", price_type="free",
        images=[{"url": "https://evil.example/a.jpg", "thumbnail_url": "https://evil.example/a.webp"}],
    )
    with pytest.raises(HTTPException) as e:
        await service.create_service(5, data)
    assert e.value.status_code == 422
    repo.create.assert_not_called()


@pytest.mark.asyncio
async def test_create_limit_duplicate_and_missing_company(repo, quiet):
    service = CompanyServicesService(repo)
    data = CompanyServiceIn(name="Замер", price_type="free")

    repo.create.side_effect = ServiceLimitReached
    with pytest.raises(HTTPException) as e:
        await service.create_service(5, data)
    assert e.value.status_code == 400

    repo.create.side_effect = ServiceNameTaken
    with pytest.raises(HTTPException) as e:
        await service.create_service(5, data)
    assert e.value.status_code == 422

    repo.create.side_effect = asyncpg.ForeignKeyViolationError("fk")
    with pytest.raises(HTTPException) as e:
        await service.create_service(999, data)
    assert e.value.status_code == 404


@pytest.mark.asyncio
async def test_new_service_is_draft_by_default():
    assert CompanyServiceIn(name="Замер", price_type="free").is_published is False


@pytest.mark.asyncio
async def test_publishing_is_its_own_journal_action(repo, quiet):
    record, _ = quiet
    repo.update.return_value = {**SERVICE_ROW, "is_published": True}
    await CompanyServicesService(repo).update_service(
        5, 1, CompanyServiceIn(name="Выезд дизайнера", price_type="free", is_published=True)
    )
    assert record.await_args.kwargs["action"] == "published"
    assert repo.update.await_args.args[2]["is_published"] is True


@pytest.mark.asyncio
async def test_unpublishing_and_plain_edit(repo, quiet):
    record, _ = quiet
    repo.get_one.return_value = {**SERVICE_ROW, "is_published": True}
    repo.update.return_value = {**SERVICE_ROW, "is_published": False}
    await CompanyServicesService(repo).update_service(
        5, 1, CompanyServiceIn(name="Выезд дизайнера", price_type="free")
    )
    assert record.await_args.kwargs["action"] == "unpublished"

    repo.get_one.return_value = SERVICE_ROW
    repo.update.return_value = SERVICE_ROW
    await CompanyServicesService(repo).update_service(
        5, 1, CompanyServiceIn(name="Выезд дизайнера", price_type="free")
    )
    assert record.await_args.kwargs["action"] == "updated"


@pytest.mark.asyncio
async def test_update_foreign_service_is_404(repo, quiet):
    record, resync = quiet
    repo.get_one.return_value = None
    service = CompanyServicesService(repo)
    with pytest.raises(HTTPException) as e:
        await service.update_service(5, 77, CompanyServiceIn(name="Замер", price_type="free"))
    assert e.value.status_code == 404
    repo.update.assert_not_called()
    record.assert_not_called()
    resync.assert_not_called()


@pytest.mark.asyncio
async def test_delete_journals_name(repo, quiet):
    record, resync = quiet
    service = CompanyServicesService(repo)
    await service.delete_service(5, 1)
    repo.delete.assert_awaited_once_with(5, 1)
    assert record.await_args.kwargs["action"] == "deleted"
    assert record.await_args.kwargs["metadata"] == {"name": "Выезд дизайнера"}
    resync.assert_called_once()


# --- Файлы убранных фото ---
# Строка меняется сразу, файл отдаётся на освобождение (services/file_release.py):
# оно сотрёт его, только если тот больше нигде не стоит.

@pytest.mark.asyncio
async def test_delete_releases_photos_of_the_service(repo, quiet, released):
    photo = _image()
    repo.delete.return_value = {**SERVICE_ROW, "images": [photo]}

    await CompanyServicesService(repo).delete_service(5, 1)

    assert released == [[photo["url"], photo["thumbnail_url"]]]


@pytest.mark.asyncio
async def test_update_releases_previous_photos(repo, quiet, released):
    """На освобождение уходит весь прежний набор: оставшиеся в услуге фото
    держит сама обновлённая строка, и проверка ссылок их не тронет."""
    old, kept = _image("a" * 64), _image("b" * 64)
    repo.get_one.return_value = {**SERVICE_ROW, "images": [old, kept]}
    repo.update.return_value = {**SERVICE_ROW, "images": [kept]}

    with patch("app.services.company_services.missing_files", AsyncMock(return_value=[])):
        await CompanyServicesService(repo).update_service(
            5, 1, CompanyServiceIn(name="Выезд дизайнера", price_type="free", images=[kept])
        )

    assert released == [[old["url"], old["thumbnail_url"], kept["url"], kept["thumbnail_url"]]]


@pytest.mark.asyncio
async def test_update_refuses_new_photo_without_file(repo, quiet, released):
    """Проверяются только новые адреса: уже стоявшее в услуге фото не повод
    отказать в сохранении описания."""
    kept, fresh = _image("b" * 64), _image("c" * 64)
    repo.get_one.return_value = {**SERVICE_ROW, "images": [kept]}
    check = AsyncMock(return_value=[fresh["url"]])

    with patch("app.services.company_services.missing_files", check):
        with pytest.raises(Exception) as exc:
            await CompanyServicesService(repo).update_service(
                5, 1, CompanyServiceIn(name="Выезд дизайнера", price_type="free", images=[kept, fresh])
            )

    assert exc.value.status_code == 422
    assert check.await_args.args[0] == [fresh["url"]]
    repo.update.assert_not_awaited()
    assert released == []


@pytest.mark.asyncio
async def test_create_refuses_photo_without_file(repo, quiet):
    photo = _image()

    with patch("app.services.company_services.missing_files", AsyncMock(return_value=[photo["url"]])):
        with pytest.raises(Exception) as exc:
            await CompanyServicesService(repo).create_service(
                5, CompanyServiceIn(name="Замер", price_type="free", images=[photo])
            )

    assert exc.value.status_code == 422
    repo.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_missing_is_404(repo, quiet):
    repo.delete.return_value = None
    with pytest.raises(HTTPException) as e:
        await CompanyServicesService(repo).delete_service(5, 1)
    assert e.value.status_code == 404


# --- Роутер ---

@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    with patch("app.main.connect_db", new_callable=AsyncMock):
        with TestClient(app) as c:
            yield c
    app.dependency_overrides.clear()


def _as(user_type: UserType, user_id: int = 1):
    async def override():
        return {"id": user_id, "username": "u", "user_type": user_type}
    app.dependency_overrides[security.get_current_user] = override


def test_meta_is_public(client):
    response = client.get("/api/company-services/meta")
    assert response.status_code == 200
    data = response.json()
    assert data["max_services"] == 20
    assert data["max_photos"] == 8
    assert data["included_max"] == 10 and data["steps_max"] == 8
    measurement = next(k for k in data["kinds"] if k["value"] == "measurement")
    assert measurement["title"] == "Выезд и замер" and measurement["hint"]
    assert {"value": "free", "title": "Бесплатно"} in data["price_types"]
    assert {"value": "sqm", "title": "за м²"} in data["units"]


def test_specialist_cannot_edit_services(client):
    _as(UserType.SPECIALIST)
    response = client.post("/api/companies/me/services", json={"name": "Замер", "price_type": "free"})
    assert response.status_code == 403


@patch("app.repositories.companies.CompanyRepository.get_id_by_user_id", new_callable=AsyncMock)
@patch("app.repositories.company_services.CompanyServicesRepository.create", new_callable=AsyncMock)
def test_company_creates_own_service(mock_create, mock_company_id, client, quiet):
    _as(UserType.COMPANY, user_id=10)
    mock_company_id.return_value = 5
    mock_create.return_value = SERVICE_ROW

    response = client.post(
        "/api/companies/me/services",
        json={"kind": "measurement", "name": "Выезд дизайнера", "price_type": "free"},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == "Выезд дизайнера"
    assert body["included"] == ["Замер окон"]
    mock_company_id.assert_awaited_once_with(10)
    assert mock_create.await_args.args[0] == 5


@patch("app.repositories.companies.CompanyRepository.get_id_by_user_id", new_callable=AsyncMock)
@patch("app.repositories.company_services.CompanyServicesRepository.get_one", new_callable=AsyncMock)
@patch("app.repositories.company_services.CompanyServicesRepository.update", new_callable=AsyncMock)
def test_company_updates_only_within_own_company(mock_update, mock_get, mock_company_id, client, quiet):
    _as(UserType.COMPANY, user_id=10)
    mock_company_id.return_value = 5
    mock_get.return_value = SERVICE_ROW
    mock_update.return_value = SERVICE_ROW

    response = client.put(
        "/api/companies/me/services/1", json={"name": "Выезд дизайнера", "price_type": "free"}
    )

    assert response.status_code == 200, response.text
    assert mock_update.await_args.args[:2] == (5, 1)


def test_invalid_body_is_422(client):
    _as(UserType.COMPANY)
    response = client.post("/api/companies/me/services", json={"name": "Замер", "price_type": "from"})
    assert response.status_code == 422


def test_company_cannot_edit_other_company(client):
    _as(UserType.COMPANY)
    assert client.get("/api/companies/7/services").status_code == 403
    assert client.post(
        "/api/companies/7/services", json={"name": "Замер", "price_type": "free"}
    ).status_code == 403
    assert client.delete("/api/companies/7/services/1").status_code == 403


@patch("app.repositories.company_services.CompanyServicesRepository.get_for_company", new_callable=AsyncMock)
def test_admin_reads_company_services(mock_get, client):
    _as(UserType.ADMIN)
    mock_get.return_value = [SERVICE_ROW]
    response = client.get("/api/companies/5/services")
    assert response.status_code == 200
    assert response.json()[0]["kind"] == "measurement"
    mock_get.assert_awaited_once_with(5)


@patch("app.repositories.company_services.CompanyServicesRepository.get_one", new_callable=AsyncMock)
def test_admin_reads_missing_service_404(mock_get, client):
    _as(UserType.ADMIN)
    mock_get.return_value = None
    assert client.get("/api/companies/5/services/9").status_code == 404


def test_services_not_in_mobile_contract():
    """Кабинетные ручки услуг — не мобильный контур; приложению услуги приезжают в карточке."""
    from app.openapi_mobile import is_mobile_operation

    assert not is_mobile_operation("/api/v1/companies/me/services", "POST")
    assert not is_mobile_operation("/api/v1/companies/me/services/{service_id}", "PUT")
    assert not is_mobile_operation("/api/v1/companies/{company_id}/services", "GET")
    assert is_mobile_operation("/api/v1/companies/{company_ref}", "GET")


def test_kind_check_matches_enum():
    """CHECK на `kind` в последней миграции, которая его задаёт, и `ServiceKind`
    — один список: код, которого нет в CHECK, упал бы на INSERT, а код из CHECK
    без подписи показался бы в кабинете сырым."""
    import re
    from pathlib import Path

    from app.models.company_services import ServiceKind

    migrations = sorted(Path(__file__).parent.parent.glob("migrations/*.sql"))
    last = [m for m in migrations if "company_services_kind_check" in m.read_text(encoding="utf-8")]
    sql = (last or [m for m in migrations if "company_services" in m.name])[-1].read_text(encoding="utf-8")
    block = re.search(r"kind IN \(([^)]*)\)", sql)
    assert block, "CHECK на kind не найден"
    codes = set(re.findall(r"'([a-z_]+)'", block.group(1)))
    assert codes == {k.value for k in ServiceKind}


@pytest.mark.asyncio
async def test_company_card_reads_only_published():
    """Карточка компании — лицо для покупателя: черновик туда не попадает."""
    from app.repositories.companies import CompanyRepository

    with patch(
        "app.repositories.company_services.CompanyServicesRepository.get_for_company",
        new_callable=AsyncMock,
    ) as get:
        get.return_value = []
        await CompanyRepository(MagicMock()).get_services(5)
    assert get.await_args.kwargs == {"include_drafts": False}


def test_services_text_indexes_only_published():
    from app.typesense.sync import _COMPANY_SERVICES_TEXT_SQL

    assert "s.is_published" in _COMPANY_SERVICES_TEXT_SQL


def test_empty_city_list_means_company_cities():
    assert CompanyServiceIn(name="Замер", price_type="free", city_ids=[]).city_ids is None
    assert CompanyServiceIn(name="Замер", price_type="free", city_ids=[3, 3, 5]).city_ids == [3, 5]


@pytest.mark.asyncio
async def test_unknown_city_rejected_before_writing(repo, quiet):
    repo.existing_city_ids.return_value = {3}
    with pytest.raises(HTTPException) as e:
        await CompanyServicesService(repo).create_service(
            5, CompanyServiceIn(name="Замер", price_type="free", city_ids=[3, 999])
        )
    assert e.value.status_code == 422
    repo.create.assert_not_called()


@pytest.mark.asyncio
async def test_known_cities_and_online_are_written(repo, quiet):
    repo.existing_city_ids.return_value = {3, 5}
    await CompanyServicesService(repo).create_service(
        5, CompanyServiceIn(name="Замер", price_type="free", city_ids=[3, 5], is_online=True)
    )
    payload = repo.create.await_args.args[1]
    assert payload["city_ids"] == [3, 5] and payload["is_online"] is True


# --- Публичная ручка одной услуги ---

def _visible_row(**over) -> dict:
    return {
        **SERVICE_ROW, "is_published": True,
        "company_name": "Шторы на заказ", "company_logo_thumbnail": None, **over,
    }


def _viewer(user: dict | None):
    async def override():
        return user
    app.dependency_overrides[security.get_current_user_optional] = override


@patch("app.repositories.company_services.CompanyServicesRepository.get_visible", new_callable=AsyncMock)
def test_public_service_by_id_and_share_code(mock_get, client):
    from app.utils.short_code import encode_id

    mock_get.return_value = _visible_row()
    _viewer(None)

    by_id = client.get("/api/v1/company-services/1")
    assert by_id.status_code == 200, by_id.text
    body = by_id.json()
    assert body["share_code"] == encode_id(1)
    assert body["share_url"].endswith(f"/s/{encode_id(1)}")
    assert body["company"] == {
        "id": 5, "name": "Шторы на заказ", "logo_thumbnail": None,
        "share_url": body["company"]["share_url"],
    }
    assert body["company"]["share_url"].endswith(f"/c/{encode_id(5)}")
    assert "company_name" not in body
    mock_get.assert_awaited_with(1, None, False)

    by_code = client.get(f"/api/v1/company-services/{encode_id(1).upper()}")
    assert by_code.status_code == 200
    mock_get.assert_awaited_with(1, None, False)


@patch("app.repositories.company_services.CompanyServicesRepository.get_visible", new_callable=AsyncMock)
def test_hidden_or_missing_service_is_404(mock_get, client):
    mock_get.return_value = None
    _viewer(None)
    response = client.get("/api/company-services/1")
    assert response.status_code == 404
    assert response.json()["detail"] == "Услуга не найдена"


@patch("app.repositories.company_services.CompanyServicesRepository.get_visible", new_callable=AsyncMock)
def test_garbage_ref_is_404_without_db(mock_get, client):
    _viewer(None)
    for ref in ("abc", "99999999999", "zzzzzzzzz"):
        assert client.get(f"/api/company-services/{ref}").status_code == 404
    mock_get.assert_not_awaited()


@patch("app.repositories.company_services.CompanyServicesRepository.get_visible", new_callable=AsyncMock)
def test_meta_is_not_taken_as_service_ref(mock_get, client):
    assert client.get("/api/company-services/meta").status_code == 200
    mock_get.assert_not_awaited()


@patch("app.repositories.company_services.CompanyServicesRepository.get_visible", new_callable=AsyncMock)
def test_viewer_passed_to_visibility_check(mock_get, client):
    mock_get.return_value = _visible_row(is_published=False)

    _viewer({"id": 10, "username": "u", "user_type": UserType.COMPANY})
    assert client.get("/api/company-services/1").status_code == 200
    mock_get.assert_awaited_with(1, 10, False)

    _viewer({"id": 3, "username": "a", "user_type": UserType.ADMIN})
    assert client.get("/api/company-services/1").status_code == 200
    mock_get.assert_awaited_with(1, 3, True)


def test_visibility_sql_follows_company_card():
    """Услуга публична только вместе с компанией — тем же правилом, что её
    карточка: иначе ссылка на услугу открывала бы скрытую компанию."""
    from app.repositories.companies import CompanyRepository
    from app.repositories.company_services import _SELECT_VISIBLE

    assert CompanyRepository._PUBLIC_SQL in _SELECT_VISIBLE
    assert "s.is_published AND" in _SELECT_VISIBLE
    assert "c.user_id = $2" in _SELECT_VISIBLE


def test_card_services_carry_share_link():
    from app.models.company_services import CompanyServiceResponse

    data = CompanyServiceResponse.model_validate(SERVICE_ROW).model_dump()
    assert data["share_code"] and data["share_url"].endswith(f"/s/{data['share_code']}")


def test_public_service_in_mobile_contract():
    from app.openapi_mobile import is_mobile_operation

    assert is_mobile_operation("/api/v1/company-services/{service_ref}", "GET")
    assert is_mobile_operation("/api/v1/company-services/meta", "GET")
