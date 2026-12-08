"""Алерты в ntfy о срабатывании лимитов обработки изображений (NEC-471).

Ценность алерта — в ответе на «кто это сделал»: одиночный отказ обычно кривой
файл, серия от одного id — попытка положить сервис по памяти. Поэтому тесты
проверяют не факт отправки, а что в сообщение попали роль и id, причём взятые
из настоящей сессии через всю цепочку запроса (middleware → зависимость auth →
контекст → клиент хранилища), а не подставленные в обход неё.
"""
import json
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.clients import s3
from app.database import get_db_pool
from app.main import app
from app.redis import get_redis
from app.routers import support as support_router
from app.utils import request_context

COMPANY_SESSION = {"id": 42, "user_type": "company", "email": "c@example.com"}
SPECIALIST_SESSION = {"id": 7, "user_type": "specialist", "email": "s@example.com"}

mock_pool = MagicMock()
mock_pool.close = AsyncMock()


@contextmanager
def _client_for(session: dict | None):
    """TestClient с настоящей get_current_user поверх Redis-мока.

    Зависимость намеренно НЕ переопределяется: подмена get_current_user обошла
    бы установку актора в контекст — ровно то, что здесь и проверяется.
    """
    redis = AsyncMock()
    redis.close = AsyncMock()
    redis.get = AsyncMock(return_value=json.dumps(session) if session else None)

    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: redis
    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)), \
            patch("app.main.create_redis_pool", AsyncMock(return_value=redis)), \
            TestClient(app) as client:
        yield client


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _reset_context():
    """Контекст живёт в ContextVar — без сброса актор протекает между тестами."""
    request_context.set_actor(None)
    request_context.set_route("", "")
    yield
    request_context.set_actor(None)


def _oversize_upload(session: dict | None):
    """Загрузка заведомо превышающего лимит тела; возвращает (ответ, вызовы notify).

    Эндпоинт здесь — картинка тех. поддержки: нужна любая загрузка кабинета,
    которая ходит через настоящую cookie-сессию и отдаёт тело в
    upload_image_stream со своим лимитом. Прежде тем же ходом снимался
    /api/upload/editor-image, снятый вместе с переездом админки на Next.js.
    """
    with patch.object(s3, "notify") as notify:
        with _client_for(session) as client:
            client.cookies.set("access_token", "tok")
            resp = client.post(
                "/api/support/images",
                files={"file": ("big.jpg",
                                b"x" * (support_router._MAX_SIZE + 1024),
                                "image/jpeg")},
            )
    return resp, notify


def test_alert_names_company_and_id():
    resp, notify = _oversize_upload(COMPANY_SESSION)
    assert resp.status_code == 400
    notify.assert_called_once()
    title, message = notify.call_args.args
    assert "Компания id=42" in message
    assert "превышен размер файла" in title
    # Маршрут ставится middleware — без него непонятно, куда именно ломились.
    assert "POST /api/support/images" in message


def test_alert_names_specialist_and_id():
    resp, notify = _oversize_upload(SPECIALIST_SESSION)
    assert resp.status_code == 400
    title, message = notify.call_args.args
    assert "Специалист id=7" in message


def test_no_session_no_upload_and_no_alert():
    """Без сессии эндпоинт отдаёт 401 и до лимитов дело не доходит."""
    resp, notify = _oversize_upload(None)
    assert resp.status_code == 401
    notify.assert_not_called()


@pytest.mark.asyncio
async def test_bomb_alert_reports_actor_and_size():
    """Bomb: в сообщении и роль с id, и заявленные размеры картинки."""
    import io

    from fastapi import HTTPException
    from PIL import Image

    from app.utils import image_processing

    buf = io.BytesIO()
    Image.new("RGB", (800, 600)).save(buf, format="JPEG")

    request_context.set_actor(COMPANY_SESSION)
    request_context.set_route("POST", "/api/companies/me/logo")

    with patch.object(image_processing, "MAX_IMAGE_PIXELS", 100), \
         patch.object(s3, "notify") as notify, \
         patch.object(s3, "_object_exists", AsyncMock(return_value=False)):
        with pytest.raises(HTTPException) as exc:
            await s3.upload_image(buf.getvalue(), "bomb.jpg",
                                  "companies/logos", "image/jpeg")
    assert exc.value.status_code == 400

    title, message = notify.call_args.args
    assert "decompression bomb" in title
    assert "Компания id=42" in message
    assert "POST /api/companies/me/logo" in message
    assert "800x600" in message


def test_describe_actor_variants():
    request_context.set_actor(None)
    assert request_context.describe_actor() == "Аноним (без сессии)"

    request_context.set_actor({"id": 1, "user_type": "admin"})
    assert request_context.describe_actor() == "Администратор id=1"

    # Незнакомая роль показывается как есть — в алерте это важнее ровного текста.
    request_context.set_actor({"id": 5, "user_type": "wizard"})
    assert "wizard" in request_context.describe_actor()


def test_notify_is_disabled_by_settings():
    """NTFY_ENABLED=False (как в тестах) — отправка даже не создаётся."""
    from app.clients import ntfy

    with patch.object(ntfy.settings, "NTFY_ENABLED", False), \
         patch.object(ntfy, "_send") as send:
        ntfy.notify("t", "m")
    send.assert_not_called()


def test_notify_outside_event_loop_does_not_raise():
    """Скрипты и синхронный код не должны падать из-за отсутствия loop."""
    from app.clients import ntfy

    with patch.object(ntfy.settings, "NTFY_ENABLED", True):
        ntfy.notify("t", "m")   # не в event loop — тихо ничего не делает


def test_cyrillic_title_is_header_safe():
    """Title у ntfy — HTTP-заголовок: кириллица только через RFC 2047."""
    from app.clients import ntfy

    encoded = ntfy._encode_header("Отказ загрузки")
    assert encoded.startswith("=?UTF-8?B?")
    encoded.encode("latin-1")   # httpx кодирует заголовки именно так
    assert ntfy._encode_header("plain ascii") == "plain ascii"
