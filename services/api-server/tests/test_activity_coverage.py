"""Покрытие журнала: события там, где их ждут, и владелец — тот, чей объект.

Тесты механизма записи живут в `test_activity.py`. Здесь — что конкретные
действия доходят до журнала и несут владельца, а не актора: именно на этом
ломалась «история изменений по специалисту», ради которой журнал и заводился.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.models import UserLogin
from app.models.activity import ActivityAction, ActivityActorKind, ActivityEntity
from app.services.users import UserService
from app.services.video_posts import _owner_kwargs


def test_owner_kwargs_splits_polymorphic_author_by_type():
    """id компаний и специалистов — из разных последовательностей. Без
    author_type ролик компании лёг бы в историю специалиста с тем же номером."""
    assert _owner_kwargs({"author_type": "company", "author_id": 7}) == {"company_id": 7}
    assert _owner_kwargs({"author_type": "specialist", "author_id": 7}) == {"specialist_id": 7}
    # Админский ролик своего владельца не имеет — остаётся только актор.
    assert _owner_kwargs({"author_type": "admin", "author_id": 1}) == {}


@pytest.mark.asyncio
async def test_failed_login_is_recorded_without_the_submitted_login():
    """Неудачный вход пишется, но введённый логин в журнал не попадает:
    перечислить по нему чужие адреса было бы тем самым, от чего единообразный
    401 и защищает."""
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_username_or_email = AsyncMock(return_value=None)

    with patch("app.services.users.record_user_activity", new=AsyncMock()) as activity:
        with pytest.raises(HTTPException) as exc:
            await UserService(repo).authenticate_user(
                UserLogin(username="stranger@example.com", password="password123"),
                ip="198.51.100.4",
                user_agent="pytest",
                session_service=MagicMock(),
            )

    assert exc.value.status_code == 401
    kwargs = activity.await_args.kwargs
    assert kwargs["action"] == ActivityAction.LOGIN_FAILED
    assert kwargs["actor_user_id"] is None
    assert kwargs["actor_kind"] == ActivityActorKind.ANONYMOUS
    assert kwargs["ip"] == "198.51.100.4"
    assert kwargs["metadata"] == {"account_exists": False}
    assert "stranger@example.com" not in repr(kwargs)


@pytest.mark.asyncio
async def test_failed_login_of_existing_account_names_whose_account_it_was():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_username_or_email = AsyncMock(
        return_value={"id": 7, "password_hash": "hash", "user_type": "company"}
    )

    with (
        patch(
            "app.services.users.security.verify_password_async",
            new=AsyncMock(return_value=False),
        ),
        patch("app.services.users.record_user_activity", new=AsyncMock()) as activity,
    ):
        with pytest.raises(HTTPException):
            await UserService(repo).authenticate_user(
                UserLogin(username="company@example.com", password="wrong-password"),
                ip=None,
                user_agent=None,
                session_service=MagicMock(),
            )

    kwargs = activity.await_args.kwargs
    assert kwargs["actor_user_id"] == 7
    assert kwargs["actor_kind"] is None  # роль подставится из users
    assert kwargs["metadata"] == {"account_exists": True}


@pytest.mark.asyncio
async def test_admin_edit_of_foreign_article_lands_in_owner_history():
    """Правку чужой статьи админом ищут в истории специалиста, а не админа."""
    from app.models.articles import ArticleAdminUpdate
    from app.services.articles import ArticleService

    article = {
        "id": 5,
        "specialist_id": 31,
        "title": "Было",
        "excerpt": "",
        "content": {"blocks": []},
        "is_published": True,
        "published_at": None,
        "created_by_admin": True,
        "author_name": "Анна",
    }
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_admin_by_id = AsyncMock(return_value=dict(article))
    repo.update = AsyncMock(return_value={**article, "title": "Стало"})
    service = ArticleService(repo)
    service.get_admin_article = AsyncMock(return_value=dict(article))
    service._hydrate_refs = AsyncMock(side_effect=lambda row: row)
    service._schedule_typesense_sync = MagicMock()

    with patch("app.services.articles.record_user_activity", new=AsyncMock()) as activity:
        await service.update_admin_article(99, 5, ArticleAdminUpdate(title="Стало"))

    kwargs = activity.await_args.kwargs
    assert kwargs["actor_user_id"] == 99
    assert kwargs["specialist_id"] == 31
    assert kwargs["entity_type"] == ActivityEntity.ARTICLE
    # reading_minutes пересчитывается сервисом и тоже попадает в список полей —
    # это правда про изменение, а не шум: текст статьи действительно поменялся.
    assert kwargs["metadata"]["fields"] == ["reading_minutes", "title"]


@pytest.mark.asyncio
async def test_journal_failure_does_not_break_the_operation():
    """Сбой журнала не должен отменять смену пароля: запись best-effort, и это
    свойство проверяется через сервис, а не только на самом помощнике."""
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_id = AsyncMock(return_value={"id": 7, "password_hash": "hash"})
    repo.update_password = AsyncMock()

    with (
        patch(
            "app.services.users.security.verify_password_async",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "app.services.activity.ActivityRepository.record_user_event",
            new=AsyncMock(side_effect=RuntimeError("journal is down")),
        ),
    ):
        message = await UserService(repo).change_password(7, "old-password", "new-password")

    assert message == "Пароль успешно обновлен"
    repo.update_password.assert_awaited_once()


# --- Правка проектов админом --------------------------------------------------
#
# У админских методов проекта нет пользователя в сигнатуре: актор приезжает из
# сессии, а владелец — специалист, чей это проект. Проверяем владельца, а не
# актора: ради истории специалиста журнал и заводился.

_PROJECT = {
    "id": 7,
    "name": "Гостиная",
    "description": None,
    "type": "design_project",
    "is_active": True,
    "is_published": False,
    "is_idea": False,
    "specialist_id": 42,
    "author_name": None,
    "created_by_admin": False,
    "products": [{"id": 10}],
    "images": [],
}


def _project_service():
    from app.services.projects import ProjectService

    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_id_raw = AsyncMock(return_value=dict(_PROJECT))
    repo.get_by_id_full = AsyncMock(return_value=dict(_PROJECT))
    repo.get_specialist_by_id = AsyncMock(return_value={"id": 42})
    repo.create_project = AsyncMock(return_value=dict(_PROJECT))
    repo.update_project = AsyncMock(return_value={**_PROJECT, "is_published": True})
    repo.replace_technologies = AsyncMock()
    repo.soft_delete_project = AsyncMock(return_value=True)
    repo.validate_product_ids = AsyncMock(return_value=[])
    repo.add_products_to_project = AsyncMock(return_value=1)
    repo.remove_product_from_project = AsyncMock(return_value=True)
    repo.replace_products = AsyncMock(return_value=[])
    repo.replace_attributes = AsyncMock(return_value=[])
    repo.get_image_by_id = AsyncMock(
        return_value={"id": 3, "project_id": 7, "image_url": "u", "thumbnail_url": "u"}
    )
    repo.delete_image = AsyncMock(return_value=True)
    repo._get_images = AsyncMock(return_value=[])
    repo.add_image = AsyncMock(return_value={"id": 3})
    repo.update_images_order = AsyncMock(return_value=[])
    service = ProjectService(repo)
    service._schedule_typesense_project_sync = MagicMock()
    service._schedule_typesense_project_delete = MagicMock()
    return service


def _upload_file():
    from io import BytesIO

    from starlette.datastructures import Headers, UploadFile

    return UploadFile(
        file=BytesIO(b"jpeg"), filename="a.jpg", headers=Headers({"content-type": "image/jpeg"})
    )


_ADMIN_PROJECT_CALLS = [
    ("admin_update_project", lambda: (7, _admin_update(is_published=True)), ActivityAction.UPDATED),
    ("admin_delete_project", lambda: (7,), ActivityAction.DELETED),
    ("admin_add_products", lambda: (7, [11]), ActivityAction.UPDATED),
    ("admin_remove_product", lambda: (7, 10), ActivityAction.UPDATED),
    ("admin_set_products", lambda: (7, [11, 12]), ActivityAction.UPDATED),
    ("admin_set_attributes", lambda: (7, [{"attribute_type_id": 1, "value": "дуб"}]), ActivityAction.UPDATED),
    ("admin_upload_image", lambda: (7, _upload_file()), ActivityAction.IMAGE_ADDED),
    ("admin_delete_image", lambda: (7, 3), ActivityAction.IMAGE_REMOVED),
    ("admin_rotate_image", lambda: (7, 3, 90), ActivityAction.UPDATED),
    ("admin_reorder_images", lambda: (7, [{"id": 3, "sort_order": 0}]), ActivityAction.REORDERED),
]


def _admin_update(**fields):
    from app.models.projects import ProjectAdminUpdate

    return ProjectAdminUpdate(**fields)


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "args", "action"), _ADMIN_PROJECT_CALLS)
async def test_admin_project_write_lands_in_specialist_history(method, args, action):
    service = _project_service()

    with (
        patch("app.services.projects.record_user_activity", new=AsyncMock()) as activity,
        patch(
            "app.services.projects.mb_upload",
            new=AsyncMock(return_value={"public_url": "u", "variants": {}}),
        ),
        patch("app.services.projects.mb_rotate", new=AsyncMock(return_value=True)),
    ):
        await getattr(service, method)(*args())

    activity.assert_awaited_once()
    kwargs = activity.await_args.kwargs
    assert kwargs["action"] == action
    assert kwargs["entity_type"] == ActivityEntity.PROJECT
    assert kwargs["entity_id"] == 7
    assert kwargs["specialist_id"] == 42


@pytest.mark.asyncio
async def test_admin_project_edit_records_publication_before_and_after():
    service = _project_service()

    with patch("app.services.projects.record_user_activity", new=AsyncMock()) as activity:
        await service.admin_update_project(7, _admin_update(is_published=True))

    assert activity.await_args.kwargs["metadata"]["changes"] == {"is_published": [False, True]}


@pytest.mark.asyncio
async def test_admin_created_interior_is_recorded():
    from app.models.projects import ProjectAdminCreate

    service = _project_service()

    with patch("app.services.projects.record_user_activity", new=AsyncMock()) as activity:
        await service.admin_create_project(
            ProjectAdminCreate(name="Гостиная", author_name="BuildShop", type="design_project")
        )

    kwargs = activity.await_args.kwargs
    assert kwargs["action"] == ActivityAction.CREATED
    assert kwargs["entity_id"] == 7
    assert kwargs["specialist_id"] is None


# --- Категория группы товаров -------------------------------------------------
#
# Карточка товара меняет категорию отдельной ручкой группы. Категория — поле
# белого списка, и «кто увёл товары в другую категорию» спрашивают чаще прочего.


def _product_group_service():
    from app.services.product_groups import ProductGroupService

    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_id = AsyncMock(return_value={"id": 50, "company_id": 2, "category_id": 10})
    repo.update_product_group = AsyncMock(
        return_value={"id": 50, "company_id": 2, "category_id": 11}
    )
    category_repo = MagicMock()
    category_repo.get_merge_state = AsyncMock(return_value={"merged_into_id": None})
    return ProductGroupService(
        product_group_repo=repo, company_repo=MagicMock(), category_repo=category_repo
    )


@pytest.mark.asyncio
async def test_group_category_change_lands_in_company_history():
    from app.models import UserType
    from app.models.product_groups import ProductGroupUpdate

    service = _product_group_service()

    with (
        # Корутину пересинхронизации закрываем сами: брошенная, она сыплет
        # RuntimeWarning «was never awaited».
        patch("app.services.product_groups.asyncio.create_task", side_effect=lambda coro: coro.close()),
        patch("app.services.product_groups.record_user_activity", new=AsyncMock()) as activity,
    ):
        await service.update_product_group(
            50, ProductGroupUpdate(category_id=11), current_user={"id": 6, "user_type": UserType.ADMIN}
        )

    kwargs = activity.await_args.kwargs
    assert kwargs["action"] == ActivityAction.UPDATED
    assert kwargs["entity_type"] == ActivityEntity.PRODUCT_GROUP
    assert kwargs["entity_id"] == 50
    assert kwargs["company_id"] == 2
    assert kwargs["actor_user_id"] == 6
    assert kwargs["metadata"]["changes"] == {"category_id": [10, 11]}


@pytest.mark.asyncio
async def test_group_category_change_by_service_token_is_a_machine_actor():
    """Скрипт раскладки ходит по X-Service-Token с `id = 0`. Пользователя 0 нет,
    и без машинного актора запись в ленте называла бы несуществующего человека."""
    from app.models import UserType
    from app.models.product_groups import ProductGroupUpdate

    service = _product_group_service()

    with (
        # Корутину пересинхронизации закрываем сами: брошенная, она сыплет
        # RuntimeWarning «was never awaited».
        patch("app.services.product_groups.asyncio.create_task", side_effect=lambda coro: coro.close()),
        patch("app.services.product_groups.record_user_activity", new=AsyncMock()) as activity,
    ):
        await service.update_product_group(
            50,
            ProductGroupUpdate(category_id=11),
            current_user={"id": 0, "service": True, "user_type": UserType.ADMIN},
        )

    kwargs = activity.await_args.kwargs
    assert kwargs["actor_user_id"] is None
    assert kwargs["actor_kind"] == ActivityActorKind.SERVICE
    assert kwargs["actor_label"] == "service-token"


# --- Восстановление пароля ----------------------------------------------------


def _password_reset_service():
    from app.services.password_reset import PasswordResetService

    reset_repo = MagicMock()
    user_repo = MagicMock()
    user_repo.pool = MagicMock()
    return PasswordResetService(reset_repo, user_repo), reset_repo, user_repo


@pytest.mark.asyncio
async def test_password_set_by_reset_link_is_recorded_for_the_account_owner():
    from datetime import UTC, datetime, timedelta

    service, reset_repo, user_repo = _password_reset_service()
    reset_repo.get_by_token = AsyncMock(
        return_value={
            "id": 1,
            "user_id": 7,
            "is_used": False,
            "expires_at": datetime.now(UTC) + timedelta(hours=1),
        }
    )
    reset_repo.mark_used = AsyncMock()
    user_repo.update_password = AsyncMock()

    with (
        patch("app.services.password_reset.security.hash_password_async", new=AsyncMock(return_value="h")),
        patch("app.services.password_reset.record_user_activity", new=AsyncMock()) as activity,
    ):
        await service.reset_password("token", "new-password", "new-password")

    kwargs = activity.await_args.kwargs
    assert kwargs["action"] == ActivityAction.PASSWORD_CHANGED
    assert kwargs["entity_type"] == ActivityEntity.ACCOUNT
    assert kwargs["entity_id"] == 7
    assert kwargs["actor_user_id"] == 7
    assert kwargs["metadata"] == {"via": "reset_link"}
    assert "token" not in repr(kwargs)


@pytest.mark.asyncio
async def test_reset_link_request_is_recorded_without_the_link():
    """Запрос ссылки — не смена пароля: пароль ещё прежний, и в ленте это должно
    читаться иначе. Сама ссылка — действующий ключ к аккаунту, в журнал не идёт."""
    service, reset_repo, user_repo = _password_reset_service()
    user_repo.get_by_username_or_email = AsyncMock(
        return_value={"id": 7, "email": "company@example.com", "deleted_at": None}
    )
    reset_repo.get_pending_token_for_user = AsyncMock(return_value={"token": "secret-token"})

    with (
        patch("app.services.password_reset.mail.send_password_reset", new=AsyncMock()),
        patch("app.services.password_reset.record_user_activity", new=AsyncMock()) as activity,
    ):
        await service._request_reset_inner("company@example.com")

    kwargs = activity.await_args.kwargs
    assert kwargs["action"] == ActivityAction.PASSWORD_RESET_REQUESTED
    assert kwargs["entity_type"] == ActivityEntity.ACCOUNT
    assert kwargs["entity_id"] == 7
    assert kwargs["actor_user_id"] is None
    assert kwargs["actor_kind"] == ActivityActorKind.ANONYMOUS
    assert "secret-token" not in repr(kwargs)


@pytest.mark.asyncio
async def test_reset_link_request_for_unknown_email_is_not_recorded():
    service, _reset_repo, user_repo = _password_reset_service()
    user_repo.get_by_username_or_email = AsyncMock(return_value=None)

    with patch("app.services.password_reset.record_user_activity", new=AsyncMock()) as activity:
        await service._request_reset_inner("stranger@example.com")

    activity.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_issued_reset_link_is_a_request_not_a_password_change():
    service, reset_repo, user_repo = _password_reset_service()
    user_repo.get_by_id = AsyncMock(return_value={"id": 7})
    reset_repo.get_pending_token_for_user = AsyncMock(return_value=None)
    reset_repo.create_token = AsyncMock(return_value={"token": "secret-token"})

    with patch("app.services.password_reset.record_user_activity", new=AsyncMock()) as activity:
        await service.create_reset_token(7, {"id": 6, "user_type": "admin"})

    kwargs = activity.await_args.kwargs
    assert kwargs["action"] == ActivityAction.PASSWORD_RESET_REQUESTED
    assert "secret-token" not in repr(kwargs)
