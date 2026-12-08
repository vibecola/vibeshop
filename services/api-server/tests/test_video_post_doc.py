"""Документ коллекции video_posts.

Проверяется отдельным файлом, потому что для видео индекс — единственный
источник карточки: детальной ручки в API нет, и всё, чего нет в документе,
приложению взять неоткуда.
"""
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from datetime import UTC, datetime

from app.config import settings
from app.typesense.sync import video_post_to_doc
from app.utils.short_code import decode_code


def _ready_row(**overrides) -> dict:
    row = {
        "id": 142,
        "author_type": "company",
        "author_id": 17,
        "company_name": "Ромашка",
        "company_logo_thumbnail": "https://s3/companies/logos/abc_thumb512.webp",
        "company_logo": "https://s3/companies/logos/abc.png",
        "specialist_name": None,
        "specialist_avatar_thumbnail": None,
        "specialist_avatar": None,
        "title": "Ремонт под ключ",
        "description": "От стяжки до сдачи",
        "status": "ready",
        "is_verified": True,
        "is_active": True,
        "duration_seconds": 47,
        "poster_url": "https://s3/video-posts/142/poster_720.webp",
        "width": 608,
        "height": 1080,
        "progress_percent": 100,
        "error_message": None,
        "created_at": datetime(2026, 8, 1, 10, 0, tzinfo=UTC),
    }
    row.update(overrides)
    return row


def test_doc_carries_dimensions():
    doc = video_post_to_doc(_ready_row())
    assert doc["width"] == 608
    assert doc["height"] == 1080


def test_doc_survives_missing_dimensions():
    """Ролики до миграции 152 и всё, что не доехало до ready, — без размеров.
    Документ обязан собираться: иначе они выпали бы из индекса целиком."""
    doc = video_post_to_doc(_ready_row(width=None, height=None))
    assert doc["width"] is None
    assert doc["height"] is None
    assert doc["is_public"] is True


def test_doc_carries_share_link():
    doc = video_post_to_doc(_ready_row())
    assert doc["share_url"].endswith(f"/v/{doc['share_code']}")
    # Обратимость — то, ради чего код вообще нужен: по нему резолвится диплинк.
    assert decode_code(doc["share_code"]) == 142


def test_share_code_is_indexed_value_not_id():
    """Код не должен быть просто id строкой — иначе ссылка выдаёт порядковый
    номер и позволяет перебирать соседние ролики руками."""
    doc = video_post_to_doc(_ready_row())
    assert doc["share_code"] != "142"
    assert len(doc["share_code"]) == 7


def test_company_author_signature():
    """Имя автора берётся из документа — второго источника у приложения нет."""
    doc = video_post_to_doc(_ready_row())
    assert doc["author_name"] == "Ромашка"
    # Миниатюра, а не полноразмерный логотип: аватар в ленте — сорок пикселей.
    assert doc["author_avatar_url"].endswith("_thumb512.webp")


def test_company_author_falls_back_to_full_logo():
    doc = video_post_to_doc(_ready_row(company_logo_thumbnail=None))
    assert doc["author_avatar_url"] == "https://s3/companies/logos/abc.png"


def test_specialist_author_signature():
    doc = video_post_to_doc(_ready_row(
        author_type="specialist", author_id=9,
        company_name=None, company_logo_thumbnail=None, company_logo=None,
        specialist_name="Иван Петров",
        specialist_avatar_thumbnail="https://s3/specialists/avatars/x_thumb512.webp",
    ))
    assert doc["author_name"] == "Иван Петров"
    assert doc["author_avatar_url"].endswith("_thumb512.webp")


def test_admin_author_is_the_platform():
    """У админского ролика подпись — площадка: личность администратора наружу
    не показывается, и строки с названием у него нет."""
    doc = video_post_to_doc(_ready_row(
        author_type="admin", author_id=1,
        company_name=None, company_logo_thumbnail=None, company_logo=None,
    ))
    assert doc["author_name"] == settings.VIDEO_POST_ADMIN_AUTHOR_NAME == "Благоустрой"


def test_author_fields_are_never_null():
    """Typesense не примет null в string-поле — документ выпал бы из индекса
    целиком из-за отсутствующего логотипа."""
    doc = video_post_to_doc(_ready_row(
        company_name=None, company_logo_thumbnail=None, company_logo=None,
    ))
    assert doc["author_name"] == ""
    assert doc["author_avatar_url"] == ""


def test_unready_video_is_not_public_but_keeps_author_fields():
    """Кабинет автора рисуется из этого же документа, поэтому у неготового
    видео обязаны остаться прогресс и текст ошибки."""
    doc = video_post_to_doc(_ready_row(
        status="processing", is_verified=False, duration_seconds=None,
        width=None, height=None, progress_percent=40, error_message=None,
    ))
    assert doc["is_public"] is False
    assert doc["status"] == "processing"
    assert doc["progress_percent"] == 40
    # Ссылка есть и до готовности: она считается из id, а не из результата
    # транскода, и автор может скопировать её заранее.
    assert decode_code(doc["share_code"]) == 142
