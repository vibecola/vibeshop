"""
Тесты сервиса статей специалистов: валидация публикации, расчёт времени
чтения, владение обложкой и удаление фотографий вместе со статьёй.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.exceptions import ForbiddenError, ValidationError
from app.models.articles import ArticleCreate, ArticleUpdate
from app.repositories.articles import ArticleRepository
from app.routers.articles import get_article as get_article_route
from app.services.articles import ArticleNotFound, ArticleService, _reading_minutes
from app.utils.short_code import build_share_url, encode_id

SPECIALIST = {"id": 5, "user_id": 10}

SAMPLE_ARTICLE = {
    "id": 1,
    "specialist_id": 5,
    "title": "Шторы в спальне",
    "excerpt": "",
    "content": {"blocks": [{"type": "paragraph", "data": {"text": "Текст статьи"}}]},
    "cover_image_id": 42,
    "cover_url": "https://s3/articles/cover.jpg",
    "is_published": False,
    "published_at": None,
    "views_count": 0,
    "reading_minutes": 1,
    "created_at": "2026-07-01T10:00:00+00:00",
    "updated_at": "2026-07-01T10:00:00+00:00",
}

SAMPLE_IMAGE = {
    "id": 42,
    "article_id": 1,
    "image_url": "https://s3/articles/cover.jpg",
    "thumbnail_url": "https://s3/articles/cover_thumb512.webp",
}


@pytest.fixture(autouse=True)
def no_typesense():
    """Фоновая индексация в тестах не нужна: закрываем корутины, чтобы не текли."""
    def _fake_schedule(coro, **kwargs):
        coro.close()
        return None

    with patch("app.services.articles.schedule", side_effect=_fake_schedule) as scheduler:
        yield scheduler


def make_service(**overrides):
    repo = MagicMock()
    repo.get_specialist_by_user_id = AsyncMock(return_value=SPECIALIST)
    repo.get_by_id = AsyncMock(return_value=dict(SAMPLE_ARTICLE))
    repo.get_published = AsyncMock(return_value=dict(SAMPLE_ARTICLE))
    repo.get_image = AsyncMock(return_value=dict(SAMPLE_IMAGE))
    repo.list_images = AsyncMock(return_value=[dict(SAMPLE_IMAGE)])
    repo.update = AsyncMock(
        side_effect=lambda article_id, fields, mark_manual=False: {
            **SAMPLE_ARTICLE,
            **fields,
        }
    )
    repo.mark_manual_edit = AsyncMock()
    repo.create = AsyncMock(return_value=dict(SAMPLE_ARTICLE))
    repo.soft_delete = AsyncMock(return_value=True)
    repo.delete_images_of_article = AsyncMock(return_value=1)
    repo.delete_image = AsyncMock(return_value=True)
    repo.increment_views = AsyncMock()
    repo.count_by_specialist = AsyncMock(return_value=0)
    for key, value in overrides.items():
        setattr(repo, key, value)
    return ArticleService(repo), repo


@pytest.mark.asyncio
async def test_public_article_prefers_specialist_avatar_thumbnail():
    pool = AsyncMock()
    pool.fetchrow.return_value = None
    repo = ArticleRepository(pool)

    await repo.get_published(1)

    query = pool.fetchrow.await_args.args[0]
    assert "COALESCE(NULLIF(s.avatar_thumbnail, ''), s.avatar) AS specialist_avatar" in query


# --- Время чтения ---

def test_reading_minutes_counts_all_block_kinds():
    content = {
        "blocks": [
            {"type": "paragraph", "data": {"text": "слово " * 100}},
            {"type": "list", "data": {"items": ["слово " * 50]}},
            {"type": "table", "data": {"content": [["слово"] * 10]}},
        ]
    }
    # 100 + 50 + 10 слов + заголовок → ~1 минута при 160 сл/мин
    assert _reading_minutes("Заголовок", content) == 1


def test_reading_minutes_counts_rows_of_timeline_and_estimate():
    """Этапы и смета лежат в data.rows, а не в data.items — их тоже считаем."""
    content = {
        "blocks": [
            {
                "type": "timeline",
                "data": {"rows": [{"name": "слово " * 100, "note": "слово " * 100}]},
            },
            {
                "type": "estimate",
                "data": {"rows": [{"name": "слово " * 100, "qty": "2", "price": "100"}]},
            },
        ]
    }
    assert _reading_minutes("", content) == 2


def test_reading_minutes_zero_for_empty_article():
    assert _reading_minutes("", {"blocks": []}) == 0


def test_reading_minutes_ignores_html_tags():
    content = {"blocks": [{"type": "paragraph", "data": {"text": "<b>раз</b> <i>два</i>"}}]}
    assert _reading_minutes("", content) == 1

@pytest.mark.asyncio
async def test_public_article_accepts_share_code_and_returns_share_url():
    service, repo = make_service()

    article = await get_article_route(encode_id(1), service)

    assert article["share_url"] == build_share_url("article", 1)
    assert article["share_url"].endswith(f"/a/{encode_id(1)}")
    repo.get_published.assert_awaited_once_with(1)
    repo.increment_views.assert_awaited_once_with(1)

# --- Валидация публикации ---

@pytest.mark.asyncio
async def test_publish_requires_title_cover_and_content():
    article = {**SAMPLE_ARTICLE, "title": "", "cover_image_id": None, "content": {"blocks": []}}
    service, _ = make_service(get_by_id=AsyncMock(return_value=article))

    with pytest.raises(ValidationError) as exc:
        await service.update_my_article(10, 1, ArticleUpdate(is_published=True))

    message = str(exc.value)
    assert "заголовок" in message
    assert "обложку" in message
    assert "содержание статьи" in message


@pytest.mark.asyncio
async def test_publish_sets_published_at():
    service, repo = make_service()

    await service.update_my_article(10, 1, ArticleUpdate(is_published=True))

    fields = repo.update.await_args.args[1]
    assert fields["is_published"] is True
    assert fields["published_at"] is not None
    assert repo.update.await_args.kwargs["mark_manual"] is True


@pytest.mark.asyncio
async def test_unpublish_clears_published_at():
    published = {
        **SAMPLE_ARTICLE,
        "is_published": True,
        "published_at": "2026-07-01T10:00:00+00:00",
    }
    service, repo = make_service(get_by_id=AsyncMock(return_value=published))

    await service.update_my_article(10, 1, ArticleUpdate(is_published=False))

    fields = repo.update.await_args.args[1]
    assert fields["is_published"] is False
    assert fields["published_at"] is None


@pytest.mark.asyncio
async def test_create_published_article_validates_content():
    service, _ = make_service()

    with pytest.raises(ValidationError):
        await service.create_my_article(10, ArticleCreate(title="", is_published=True))


# --- Владение ---

@pytest.mark.asyncio
async def test_foreign_article_is_forbidden():
    foreign = {**SAMPLE_ARTICLE, "specialist_id": 999}
    service, _ = make_service(get_by_id=AsyncMock(return_value=foreign))

    with pytest.raises(ForbiddenError):
        await service.get_my_article(10, 1)


@pytest.mark.asyncio
async def test_missing_article_raises_not_found():
    service, _ = make_service(get_by_id=AsyncMock(return_value=None))

    with pytest.raises(ArticleNotFound):
        await service.get_my_article(10, 1)


@pytest.mark.asyncio
async def test_cover_from_another_article_is_rejected():
    other_image = {**SAMPLE_IMAGE, "article_id": 777}
    service, _ = make_service(get_image=AsyncMock(return_value=other_image))

    with pytest.raises(ValidationError):
        await service.update_my_article(10, 1, ArticleUpdate(cover_image_id=42))


# --- Удаление ---

# Ни одно из удалений не стирает файл само: ключи адресуются содержимым, и то
# же фото может стоять в другой статье. Так уже пропадали фото проекта — админ
# убрал дубль, а вместе с ним ушёл файл оставшегося экземпляра. Строка
# удаляется сразу, файл отдаётся на освобождение (services/file_release.py),
# которое сотрёт его, только если он больше ничей.

@pytest.mark.asyncio
async def test_delete_article_removes_image_rows_and_releases_files(bucket, released):
    service, repo = make_service()

    await service.delete_my_article(10, 1)

    repo.soft_delete.assert_awaited_once_with(1)
    repo.delete_images_of_article.assert_awaited_once_with(1)
    assert released == [[SAMPLE_IMAGE["image_url"], SAMPLE_IMAGE["thumbnail_url"]]]
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_delete_article_releases_files(bucket, released):
    service, repo = make_service()

    with patch("app.services.articles.record_user_activity", new=AsyncMock()):
        await service.delete_admin_article(1, 1)

    repo.delete_images_of_article.assert_awaited_once_with(1)
    assert released == [[SAMPLE_IMAGE["image_url"], SAMPLE_IMAGE["thumbnail_url"]]]
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_image_removes_row_and_releases_file(bucket, released):
    service, repo = make_service()

    with patch("app.services.articles.record_user_activity", new=AsyncMock()):
        await service.delete_image(10, 1, 42)

    repo.delete_image.assert_awaited_once_with(42)
    assert released == [[SAMPLE_IMAGE["image_url"], SAMPLE_IMAGE["thumbnail_url"]]]
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_delete_image_removes_row_and_releases_file(bucket, released):
    service, repo = make_service()

    await service.delete_admin_image(1, 42)

    repo.delete_image.assert_awaited_once_with(42)
    assert released == [[SAMPLE_IMAGE["image_url"], SAMPLE_IMAGE["thumbnail_url"]]]
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("call", [
    lambda service, file: service.upload_image(10, 1, file),
    lambda service, file: service.upload_admin_image(1, file),
])
async def test_upload_failed_to_register_releases_file(bucket, released, call):
    """Загрузка могла попасть в уже лежащий объект — чужой, а не только что созданный."""
    service, repo = make_service(list_images=AsyncMock(return_value=[]))
    repo.add_image = AsyncMock(side_effect=RuntimeError("db failed"))
    file = MagicMock()
    file.content_type = "image/jpeg"
    file.filename = "photo.jpg"
    upload_result = {
        "public_url": "https://s3/articles/photo.jpg",
        "variants": {"thumbnail": "https://s3/articles/photo_thumb512.webp"},
    }

    with patch("app.services.articles.mb_upload_stream", new=AsyncMock(return_value=upload_result)):
        with pytest.raises(RuntimeError, match="db failed"):
            await call(service, file)

    assert released == [[upload_result["public_url"], upload_result["variants"]["thumbnail"]]]
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_article_removes_document_from_typesense(no_typesense):
    """Кабинет читает список из Typesense — удалённая статья должна уйти из индекса."""
    service, _ = make_service()

    await service.delete_my_article(10, 1)

    assert no_typesense.call_count == 1


@pytest.mark.asyncio
async def test_update_article_reindexes(no_typesense):
    service, _ = make_service()

    await service.update_my_article(10, 1, ArticleUpdate(title="Новый заголовок"))

    assert no_typesense.call_count == 1


# --- Загрузка фото ---

@pytest.mark.asyncio
async def test_upload_rejects_unsupported_content_type():
    service, _ = make_service()
    file = MagicMock()
    file.content_type = "image/gif"
    file.filename = "anim.gif"

    with pytest.raises(ValidationError):
        await service.upload_image(10, 1, file)


@pytest.mark.asyncio
async def test_upload_registers_image_for_article():
    service, repo = make_service()
    repo.add_image = AsyncMock(return_value={**SAMPLE_IMAGE, "id": 77})
    file = MagicMock()
    file.content_type = "image/jpeg"
    file.filename = "photo.jpg"

    upload_result = {
        "public_url": "https://s3/articles/photo.jpg",
        "variants": {"thumbnail": "https://s3/articles/photo_thumb512.webp"},
    }
    with patch("app.services.articles.mb_upload_stream", new=AsyncMock(return_value=upload_result)):
        image = await service.upload_image(10, 1, file)

    assert image["id"] == 77
    repo.add_image.assert_awaited_once_with(
        1, "https://s3/articles/photo.jpg", "https://s3/articles/photo_thumb512.webp"
    )
