from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.clients import integrations


@pytest.mark.asyncio
async def test_integrations_request_sends_admin_token_and_base_url():
    fake_client = AsyncMock()
    fake_client.is_closed = False
    fake_client.request = AsyncMock(return_value=httpx.Response(200, json={"ok": True}))

    with (
        patch.object(integrations.settings, "INTEGRATIONS_BASE_URL", "http://integrations:8080/"),
        patch.object(integrations.settings, "ADMIN_TOKEN", "adm-tok"),
        patch.object(integrations, "get_http_client", return_value=fake_client),
    ):
        resp = await integrations.request("POST", "/internal/v1/ai/chat", json={"messages": []})

    assert resp.status_code == 200
    fake_client.request.assert_awaited_once_with(
        "POST",
        "http://integrations:8080/internal/v1/ai/chat",
        headers={"Accept": "application/json", "X-Admin-Token": "adm-tok"},
        json={"messages": []},
    )
