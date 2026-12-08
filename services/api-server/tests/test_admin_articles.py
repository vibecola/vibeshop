from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError as PydanticValidationError

from app.api_versions import build_v1
from app.config import settings
from app.exceptions import ValidationError
from app.models.articles import ArticleAdminCreate, ArticleAdminUpdate, ArticlePublicResponse
from app.routers import admin_articles as admin_articles_router
from app.routers.articles import get_article_service
from app.services.articles import _MAX_ARTICLES_PER_SPECIALIST, ArticleService
from app.typesense.indexer import article_to_doc
from app.typesense.visibility import article_is_public
from tests.route_list import flat_routes

ADMIN_ARTICLE = {
    "id": 7,
    "specialist_id": None,
    "author_name": "Анна Смирнова",
    "created_by_admin": True,
    "title": "Интерьер без профиля",
    "excerpt": "",
    "content": {"blocks": []},
    "cover_image_id": None,
    "cover_url": None,
    "is_published": False,
    "published_at": None,
    "views_count": 0,
    "reading_minutes": 1,
    "created_at": datetime(2026, 7, 28, tzinfo=UTC),
    "updated_at": datetime(2026, 7, 28, tzinfo=UTC),
}


def make_service():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.create = AsyncMock(return_value=dict(ADMIN_ARTICLE))
    repo.get_by_id = AsyncMock(return_value=dict(ADMIN_ARTICLE))
    repo.get_published = AsyncMock(return_value=dict(ADMIN_ARTICLE))
    repo.increment_views = AsyncMock()
    repo.update = AsyncMock(
        side_effect=lambda article_id, fields, mark_manual=False: {
            **ADMIN_ARTICLE,
            **fields,
        }
    )
    return ArticleService(repo), repo


def test_admin_article_requires_author_name():
    with pytest.raises(PydanticValidationError):
        ArticleAdminCreate(author_name="")


@pytest.mark.asyncio
async def test_admin_creates_article_without_specialist():
    service, repo = make_service()

    def close_scheduled(coro):
        coro.close()

    with (
        patch("app.services.articles.schedule", side_effect=close_scheduled),
        patch("app.services.articles.record_user_activity", new=AsyncMock()),
    ):
        result = await service.create_admin_article(
            42,
            ArticleAdminCreate(author_name="  Анна Смирнова  ", title="Черновик"),
        )

    assert result["specialist_id"] is None
    assert repo.create.await_args.kwargs["specialist_id"] is None
    payload = repo.create.await_args.kwargs["data"]
    assert payload["created_by_admin"] is True
    assert payload["author_name"] == "Анна Смирнова"


@pytest.mark.asyncio
async def test_admin_can_change_author_and_detach_specialist():
    service, repo = make_service()

    def close_scheduled(coro):
        coro.close()

    with (
        patch("app.services.articles.schedule", side_effect=close_scheduled),
        patch("app.services.articles.record_user_activity", new=AsyncMock()),
    ):
        await service.update_admin_article(
            42,
            7,
            ArticleAdminUpdate(author_name="Мария Орлова", specialist_id=None),
        )

    fields = repo.update.await_args.args[1]
    assert fields["author_name"] == "Мария Орлова"
    assert fields["specialist_id"] is None
    assert repo.update.await_args.kwargs == {}


def test_published_admin_article_is_public_without_specialist():
    row = {**ADMIN_ARTICLE, "is_published": True}
    assert article_is_public(row) is True
    doc = article_to_doc(row)
    assert doc["is_public"] is True
    assert doc["created_by_admin"] is True
    assert doc["specialist_name"] == "Анна Смирнова"
    assert "author_name" not in doc
    assert "specialist_id" not in doc


def test_public_response_accepts_article_without_registered_owner():
    response = ArticlePublicResponse(
        **{
            key: value
            for key, value in ADMIN_ARTICLE.items()
            if key
            in {
                "id",
                "title",
                "excerpt",
                "content",
                "cover_url",
                "published_at",
                "views_count",
                "reading_minutes",
                "specialist_id",
                "author_name",
                "created_by_admin",
            }
        }
    )
    assert response.specialist_id is None
    assert response.author_name == "Анна Смирнова"


@pytest.mark.asyncio
async def test_public_admin_article_uses_authored_name_as_specialist_name():
    service, repo = make_service()
    repo.get_published.return_value = {
        **ADMIN_ARTICLE,
        "is_published": True,
        "specialist_id": 5,
        "specialist_name": "Profile author",
    }

    result = await service.get_published_article(7)

    assert result["specialist_name"] == ADMIN_ARTICLE["author_name"]
    assert result["author_name"] == ADMIN_ARTICLE["author_name"]


def test_admin_article_routes_are_registered():
    paths = {route.path for route in flat_routes(build_v1().routes)}
    assert "/admin/articles" in paths
    assert "/admin/articles/{article_id}" in paths
    assert "/admin/articles/{article_id}/images" in paths


def test_service_token_authorizes_article_admin_endpoints():
    app = FastAPI()
    app.include_router(admin_articles_router.router)
    service = MagicMock()
    service.get_admin_article = AsyncMock(return_value=dict(ADMIN_ARTICLE))
    app.dependency_overrides[get_article_service] = lambda: service

    response = TestClient(app).get(
        "/admin/articles/7",
        headers={"X-Service-Token": settings.SERVICE_TOKEN},
    )

    assert response.status_code == 200
    service.get_admin_article.assert_awaited_once_with(7)


def test_invalid_service_token_does_not_authorize_article_admin_endpoints():
    app = FastAPI()
    app.include_router(admin_articles_router.router)
    service = MagicMock()
    service.get_admin_article = AsyncMock(return_value=dict(ADMIN_ARTICLE))
    app.dependency_overrides[get_article_service] = lambda: service

    response = TestClient(app).get(
        "/admin/articles/7",
        headers={"X-Service-Token": "wrong-service-token"},
    )

    assert response.status_code == 403
    service.get_admin_article.assert_not_awaited()


# --- Тестовый токен (X-Test-Token) ---
#
# Токен для внешних читателей: открывает чтение статьи и ничего больше.


def _test_token_app():
    app = FastAPI()
    app.include_router(admin_articles_router.router)
    service = MagicMock()
    service.get_admin_article = AsyncMock(return_value=dict(ADMIN_ARTICLE))
    service.update_admin_article = AsyncMock(return_value=dict(ADMIN_ARTICLE))
    service.delete_admin_article = AsyncMock()
    service.create_admin_article = AsyncMock(return_value=dict(ADMIN_ARTICLE))
    app.dependency_overrides[get_article_service] = lambda: service
    return app, service


def test_test_token_reads_article():
    app, service = _test_token_app()

    with patch.object(settings, "TEST_TOKEN", "test-token-value"):
        response = TestClient(app).get(
            "/admin/articles/7",
            headers={"X-Test-Token": "test-token-value"},
        )

    assert response.status_code == 200
    service.get_admin_article.assert_awaited_once_with(7)


def test_invalid_test_token_is_rejected():
    app, service = _test_token_app()

    with patch.object(settings, "TEST_TOKEN", "test-token-value"):
        response = TestClient(app).get(
            "/admin/articles/7",
            headers={"X-Test-Token": "wrong-token"},
        )

    assert response.status_code == 403
    service.get_admin_article.assert_not_awaited()


def test_test_token_is_rejected_when_not_configured():
    app, service = _test_token_app()

    with patch.object(settings, "TEST_TOKEN", ""):
        response = TestClient(app).get(
            "/admin/articles/7",
            headers={"X-Test-Token": "test-token-value"},
        )

    assert response.status_code == 403
    service.get_admin_article.assert_not_awaited()


@pytest.mark.parametrize(
    "method,path,kwargs",
    [
        ("post", "/admin/articles", {"json": {"author_name": "Тест"}}),
        ("patch", "/admin/articles/7", {"json": {"title": "Переименовано"}}),
        ("delete", "/admin/articles/7", {}),
        ("delete", "/admin/articles/7/images/1", {}),
    ],
)
def test_test_token_cannot_write(method, path, kwargs):
    """Всё, кроме чтения статьи, тестовому токену закрыто."""
    app, service = _test_token_app()

    with patch.object(settings, "TEST_TOKEN", "test-token-value"):
        response = getattr(TestClient(app), method)(
            path, headers={"X-Test-Token": "test-token-value"}, **kwargs
        )

    assert response.status_code in (401, 403)
    service.create_admin_article.assert_not_awaited()
    service.update_admin_article.assert_not_awaited()
    service.delete_admin_article.assert_not_awaited()


def test_service_token_still_reads_article_with_new_dependency():
    """Смена зависимости на чтении не должна ломать сервисный токен."""
    app, service = _test_token_app()

    response = TestClient(app).get(
        "/admin/articles/7",
        headers={"X-Service-Token": settings.SERVICE_TOKEN},
    )

    assert response.status_code == 200
    service.get_admin_article.assert_awaited_once_with(7)


# --- Упоминания участников платформы (profileRef) ---

PROFILE_ARTICLE = {
    **ADMIN_ARTICLE,
    "content": {
        "blocks": [
            {
                "type": "profileRef",
                "data": {
                    "kind": "specialist",
                    "id": "31",
                    "name": "Старое имя",
                    "note": "старая роль",
                    "photo": "https://old/avatar.jpg",
                    "contacts": "тел. 8 (918) 000 00 00",
                    "ad": True,
                },
            },
            {
                "type": "profileRef",
                "data": {"kind": "company", "id": "77", "name": "Скрытая компания"},
            },
            {"type": "profileRef", "data": {"name": "Parketura", "note": "салон"}},
            {
                "type": "image",
                "data": {
                    "file": {"url": "https://cdn/shot.jpg"},
                    "ref": {"kind": "specialist", "id": "31", "name": "Старое имя"},
                },
            },
        ]
    },
}


def make_profile_service():
    service, repo = make_service()
    # deepcopy: подстановка правит блоки на месте, а образец переиспользуется
    repo.get_by_id = AsyncMock(side_effect=lambda *_: deepcopy(PROFILE_ARTICLE))
    repo.get_published = AsyncMock(side_effect=lambda *_: deepcopy(PROFILE_ARTICLE))
    repo.get_profile_briefs = AsyncMock(
        return_value={
            ("specialist", 31): {
                "id": 31,
                "name": "Ольга Никитюк",
                "note": "Архитектор, Дизайнер интерьера",
                "photo": "https://cdn/new-avatar.png",
            }
        }
    )
    return service, repo


@pytest.mark.asyncio
async def test_profile_ref_takes_name_role_and_photo_from_profile():
    service, repo = make_profile_service()

    article = await service.get_admin_article(7)

    linked = article["content"]["blocks"][0]["data"]
    assert linked["name"] == "Ольга Никитюк"
    assert linked["note"] == "Архитектор, Дизайнер интерьера"
    assert linked["photo"] == "https://cdn/new-avatar.png"
    # Контакты и маркировку пишет автор — их профиль не трогает
    assert linked["contacts"] == "тел. 8 (918) 000 00 00"
    assert linked["ad"] is True
    repo.get_profile_briefs.assert_awaited_once_with([31], [77])


@pytest.mark.asyncio
async def test_profile_ref_of_hidden_profile_loses_its_link():
    service, _ = make_profile_service()

    article = await service.get_admin_article(7)

    hidden = article["content"]["blocks"][1]["data"]
    assert "id" not in hidden and "kind" not in hidden
    assert hidden["name"] == "Скрытая компания"


@pytest.mark.asyncio
async def test_manual_profile_ref_is_left_to_the_author():
    service, _ = make_profile_service()

    article = await service.get_admin_article(7)

    manual = article["content"]["blocks"][2]["data"]
    assert manual == {"name": "Parketura", "note": "салон"}


@pytest.mark.asyncio
async def test_legacy_photo_ref_is_refreshed_too():
    service, _ = make_profile_service()

    article = await service.get_published_article(7)

    ref = article["content"]["blocks"][3]["data"]["ref"]
    assert ref["name"] == "Ольга Никитюк"
    assert ref["photo"] == "https://cdn/new-avatar.png"


@pytest.mark.asyncio
async def test_broken_profile_lookup_keeps_stored_values():
    service, repo = make_profile_service()
    repo.get_profile_briefs = AsyncMock(side_effect=RuntimeError("db down"))

    article = await service.get_admin_article(7)

    assert article["content"]["blocks"][0]["data"]["name"] == "Старое имя"


# --- Карточки каталога (product, productSet, projectRef) ---

CATALOG_ARTICLE = {
    **ADMIN_ARTICLE,
    "content": {
        "blocks": [
            {
                "type": "product",
                "data": {
                    "id": "1024",
                    "name": "Старое название",
                    "company_name": "Старый магазин",
                    "price": 999,
                    "photo": "https://old/product.jpg",
                },
            },
            {"type": "product", "data": {"id": "2048", "name": "Снятый с продажи"}},
            {
                "type": "productSet",
                "data": {
                    "title": "Что использовано",
                    "items": [
                        {"id": "1024", "name": "Старое название", "price": 999},
                        {"id": "2048", "name": "Снятый с продажи", "price": 500},
                    ],
                },
            },
            {"type": "projectRef", "data": {"id": "77", "name": "Старый проект", "meta": ""}},
            {"type": "projectRef", "data": {"id": "88", "name": "Скрытый проект"}},
        ]
    },
}


def make_catalog_service():
    service, repo = make_service()
    repo.get_by_id = AsyncMock(side_effect=lambda *_: deepcopy(CATALOG_ARTICLE))
    repo.get_profile_briefs = AsyncMock(return_value={})
    repo.get_product_briefs = AsyncMock(
        return_value={
            1024: {
                "id": 1024,
                "name": "Керамогранит Marazzi 60×60",
                "company_name": "СтройДом",
                "price": Decimal("1250.00"),
                "photo": "https://cdn/new-product.webp",
            }
        }
    )
    repo.get_project_briefs = AsyncMock(
        return_value={
            77: {
                "id": 77,
                "name": "Квартира 92 м² в ЖК Символ",
                "type": "design_project",
                "product_count": 34,
                "cover": "https://cdn/new-cover.webp",
            }
        }
    )
    return service, repo


@pytest.mark.asyncio
async def test_product_card_takes_name_price_and_photo_from_catalog():
    service, repo = make_catalog_service()

    article = await service.get_admin_article(7)

    card = article["content"]["blocks"][0]["data"]
    assert card["name"] == "Керамогранит Marazzi 60×60"
    assert card["company_name"] == "СтройДом"
    assert card["price"] == 1250
    assert card["photo"] == "https://cdn/new-product.webp"
    repo.get_product_briefs.assert_awaited_once_with([1024, 2048])


@pytest.mark.asyncio
async def test_product_card_shows_the_company_price_without_discount_fields():
    # Промокод БЛАГО (NEC-612): скидка живёт только в корзине, карточка — полная цена.
    service, repo = make_catalog_service()
    repo.get_product_briefs.return_value[1024].update(price=Decimal("1250.00"))

    article = await service.get_admin_article(7)

    card = article["content"]["blocks"][0]["data"]
    assert card["price"] == 1250
    assert "company_discount_percent" not in card
    assert "price_before_company_discount" not in card
    assert "company_discount_ends_at" not in card


@pytest.mark.asyncio
async def test_ended_discount_leaves_no_trace_in_the_stored_card():
    # Блок статьи хранит то, что было при вставке: поля прошлой скидки
    # не должны пережить её.
    service, repo = make_catalog_service()
    stored = deepcopy(CATALOG_ARTICLE)
    stored["content"]["blocks"][0]["data"].update(
        company_discount_percent=10, price_before_company_discount=1250
    )
    repo.get_by_id = AsyncMock(side_effect=lambda *_: deepcopy(stored))

    article = await service.get_admin_article(7)

    card = article["content"]["blocks"][0]["data"]
    assert "company_discount_percent" not in card
    assert "price_before_company_discount" not in card


@pytest.mark.asyncio
async def test_product_card_of_hidden_product_goes_dark():
    service, _ = make_catalog_service()

    article = await service.get_admin_article(7)

    assert article["content"]["blocks"][1]["data"]["id"] == ""


@pytest.mark.asyncio
async def test_hidden_product_leaves_the_set():
    service, _ = make_catalog_service()

    article = await service.get_admin_article(7)

    items = article["content"]["blocks"][2]["data"]["items"]
    assert [i["id"] for i in items] == ["1024"]
    assert items[0]["price"] == 1250


@pytest.mark.asyncio
async def test_project_card_is_refreshed_with_its_meta():
    service, _ = make_catalog_service()

    article = await service.get_admin_article(7)

    card = article["content"]["blocks"][3]["data"]
    assert card["name"] == "Квартира 92 м² в ЖК Символ"
    assert card["meta"] == "Дизайн-проект · 34 товаров"
    assert card["cover"] == "https://cdn/new-cover.webp"
    assert article["content"]["blocks"][4]["data"]["id"] == ""


@pytest.mark.asyncio
async def test_broken_catalog_lookup_keeps_stored_values():
    service, repo = make_catalog_service()
    repo.get_product_briefs = AsyncMock(side_effect=RuntimeError("db down"))

    article = await service.get_admin_article(7)

    assert article["content"]["blocks"][0]["data"]["name"] == "Старое название"
    assert article["content"]["blocks"][0]["data"]["price"] == 999


@pytest.mark.asyncio
async def test_own_photo_survives_but_name_and_role_still_come_from_profile():
    service, repo = make_profile_service()
    own = deepcopy(PROFILE_ARTICLE)
    own["content"]["blocks"][0]["data"]["photo"] = "https://cdn/shoot-portrait.jpg"
    own["content"]["blocks"][0]["data"]["photoCustom"] = True
    repo.get_by_id = AsyncMock(side_effect=lambda *_: deepcopy(own))

    article = await service.get_admin_article(7)

    card = article["content"]["blocks"][0]["data"]
    assert card["photo"] == "https://cdn/shoot-portrait.jpg"
    assert card["name"] == "Ольга Никитюк"
    assert card["note"] == "Архитектор, Дизайнер интерьера"


@pytest.mark.asyncio
async def test_own_role_survives_but_name_still_comes_from_profile():
    service, repo = make_profile_service()
    own = deepcopy(PROFILE_ARTICLE)
    own["content"]["blocks"][0]["data"]["note"] = "главный архитектор АБ «НОВАЯ Р.А.С.А.»"
    own["content"]["blocks"][0]["data"]["noteCustom"] = True
    repo.get_by_id = AsyncMock(side_effect=lambda *_: deepcopy(own))

    article = await service.get_admin_article(7)

    card = article["content"]["blocks"][0]["data"]
    assert card["note"] == "главный архитектор АБ «НОВАЯ Р.А.С.А.»"
    assert card["name"] == "Ольга Никитюк"


# --- Передача статьи специалисту ---
#
# Передача — не то же самое, что PATCH со specialist_id: тот лишь проставляет
# привязку, оставляя статью админской, а передача снимает created_by_admin,
# и статья уходит из админского списка в кабинет специалиста.


def make_transfer_service():
    service, repo = make_service()
    repo.get_specialist_by_id = AsyncMock(return_value={"id": 5, "full_name": "Ольга Никитюк"})
    repo.count_by_specialist = AsyncMock(return_value=0)
    return service, repo


@pytest.mark.asyncio
async def test_transfer_hands_article_over_to_specialist():
    service, repo = make_transfer_service()

    with (
        patch("app.services.articles.schedule", side_effect=lambda coro: coro.close()),
        patch("app.services.articles.record_user_activity", new=AsyncMock()),
    ):
        result = await service.transfer_admin_article(42, 7, specialist_id=5)

    fields = repo.update.await_args.args[1]
    assert fields == {
        "specialist_id": 5,
        "created_by_admin": False,
        "author_name": None,
    }
    assert result["specialist_id"] == 5
    assert result["created_by_admin"] is False


@pytest.mark.asyncio
async def test_transfer_refuses_article_that_already_belongs_to_specialist():
    service, repo = make_transfer_service()
    repo.get_by_id = AsyncMock(
        return_value={**ADMIN_ARTICLE, "created_by_admin": False, "specialist_id": 3}
    )

    with pytest.raises(ValidationError):
        await service.transfer_admin_article(42, 7, specialist_id=5)
    repo.update.assert_not_awaited()


@pytest.mark.asyncio
async def test_transfer_refuses_unknown_specialist():
    service, repo = make_transfer_service()
    repo.get_specialist_by_id = AsyncMock(return_value=None)

    with pytest.raises(ValidationError):
        await service.transfer_admin_article(42, 7, specialist_id=999)
    repo.update.assert_not_awaited()


@pytest.mark.asyncio
async def test_transfer_respects_specialist_article_limit():
    """Иначе передачей обходился бы лимит, который действует при создании."""
    service, repo = make_transfer_service()
    repo.count_by_specialist = AsyncMock(return_value=_MAX_ARTICLES_PER_SPECIALIST)

    with pytest.raises(ValidationError):
        await service.transfer_admin_article(42, 7, specialist_id=5)
    repo.update.assert_not_awaited()


def test_transferred_article_leaves_admin_list_and_follows_specialist_profile():
    """Публичность переданной статьи держится уже на профиле специалиста."""
    row = {
        **ADMIN_ARTICLE,
        "is_published": True,
        "created_by_admin": False,
        "author_name": None,
        "specialist_id": 5,
        "specialist_name": "Ольга Никитюк",
        "specialist_is_verified": False,
        "specialist_is_published": True,
    }
    doc = article_to_doc(row)
    assert doc["created_by_admin"] is False
    assert doc["specialist_id"] == 5
    assert doc["is_public"] is False

    verified = article_to_doc({**row, "specialist_is_verified": True})
    assert verified["is_public"] is True


def test_transfer_route_is_registered():
    paths = {route.path for route in flat_routes(build_v1().routes)}
    assert "/admin/articles/{article_id}/transfer" in paths
