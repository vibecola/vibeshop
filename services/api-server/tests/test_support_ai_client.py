from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.clients import gptunnel as svc
from app.clients.gptunnel import GptunnelError, chat_completion


@pytest.mark.asyncio
async def test_returns_content_from_integrations():
    mock_req = AsyncMock(
        return_value=httpx.Response(200, json={"content": "<text>ответ</text>"})
    )
    with patch.object(svc.integrations, "request", mock_req):
        result = await chat_completion([{"role": "user", "content": "привет"}])

    assert result == "<text>ответ</text>"
    assert mock_req.await_args.args[:2] == ("POST", "/internal/v1/ai/chat")
    assert mock_req.await_args.kwargs["json"] == {
        "messages": [{"role": "user", "content": "привет"}]
    }


@pytest.mark.asyncio
async def test_http_error_becomes_gptunnel_error():
    resp = httpx.Response(502, json={"detail": "AI /chat вернул 500: boom", "transient": False})
    with patch.object(svc.integrations, "request", AsyncMock(return_value=resp)):
        with pytest.raises(GptunnelError, match="500"):
            await chat_completion([{"role": "user", "content": "q"}])


@pytest.mark.asyncio
async def test_timeout_becomes_gptunnel_error():
    with patch.object(
        svc.integrations, "request", AsyncMock(side_effect=httpx.ReadTimeout("slow"))
    ):
        with pytest.raises(GptunnelError):
            await chat_completion([{"role": "user", "content": "q"}])


@pytest.mark.asyncio
async def test_blank_content_is_error():
    resp = httpx.Response(200, json={"content": "   "})
    with patch.object(svc.integrations, "request", AsyncMock(return_value=resp)):
        with pytest.raises(GptunnelError):
            await chat_completion([{"role": "user", "content": "q"}])


@pytest.mark.asyncio
async def test_non_json_body_is_gptunnel_error():
    resp = httpx.Response(200, text="<html>502 Bad Gateway</html>")
    with patch.object(svc.integrations, "request", AsyncMock(return_value=resp)):
        with pytest.raises(GptunnelError):
            await chat_completion([{"role": "user", "content": "q"}])


@pytest.mark.asyncio
async def test_non_string_content_is_gptunnel_error():
    resp = httpx.Response(200, json={"content": {"parts": ["x"]}})
    with patch.object(svc.integrations, "request", AsyncMock(return_value=resp)):
        with pytest.raises(GptunnelError):
            await chat_completion([{"role": "user", "content": "q"}])
