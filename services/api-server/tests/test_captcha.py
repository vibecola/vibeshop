from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.config import settings
from app.utils.captcha import verify_captcha


def _set_env(monkeypatch, env, required=None):
    monkeypatch.setattr(settings, "ENV", env)
    monkeypatch.setattr(settings, "CAPTCHA_REQUIRED", required)


@pytest.mark.asyncio
@pytest.mark.parametrize("token", [None, "", "protuhshiy-token"])
async def test_dev_skips_captcha_entirely(monkeypatch, token):
    """В dev проверка не идёт ни в какой форме — ни без токена, ни с ним.

    Проверяем не только отсутствие исключения, но и то, что сетевого вызова
    не было: иначе локально без поднятого cap ветка с токеном отвечала бы 503.
    """
    _set_env(monkeypatch, "dev")

    with patch("app.utils.captcha.httpx.AsyncClient") as mock_client:
        await verify_captcha(token)

    mock_client.assert_not_called()


@pytest.mark.asyncio
async def test_non_dev_still_requires_token(monkeypatch):
    _set_env(monkeypatch, "production")

    with pytest.raises(HTTPException) as exc:
        await verify_captcha(None)

    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_staging_is_not_dev(monkeypatch):
    """Выключена капча только в dev: любой другой контур смотрит наружу."""
    _set_env(monkeypatch, "staging")

    with pytest.raises(HTTPException):
        await verify_captcha(None)


@pytest.mark.asyncio
async def test_dev_can_turn_captcha_back_on(monkeypatch):
    """CAPTCHA_REQUIRED=true нужен, когда правишь саму капчу локально."""
    _set_env(monkeypatch, "dev", required=True)

    with pytest.raises(HTTPException) as exc:
        await verify_captcha(None)

    assert exc.value.status_code == 400
