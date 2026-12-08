from unittest.mock import AsyncMock, patch

import pytest

from app.services import mail


def test_render_magic_login_contains_code_and_ttl():
    html = mail.render("magic_login.html", code="123456", ttl_minutes=15)
    assert html.count("123456") >= 1
    assert "15" in html  # ttl
    assert "Войти" not in html  # больше нет кнопки-ссылки


@pytest.mark.asyncio
async def test_send_magic_login_code_calls_transport():
    with patch("app.services.mail.send_email", new=AsyncMock()) as send:
        await mail.send_magic_login_code("user@example.com", "123456", 15)
    send.assert_awaited_once()
    kwargs = send.await_args.kwargs
    assert kwargs["to"] == "user@example.com"
    assert "123456" in kwargs["text"]
    assert "123456" in kwargs["html"]
