from io import BytesIO
from unittest.mock import AsyncMock, Mock

import pytest
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook

from app.database import get_db_pool
from app.main import app
from app.utils.security import get_current_user_optional

EXPORT_URL = "/api/admin/content-gaps.xlsx"


@pytest.fixture
def pool(monkeypatch):
    pool = Mock()
    pool.fetch = AsyncMock(return_value=[])
    monkeypatch.setitem(app.dependency_overrides, get_db_pool, lambda: pool)
    return pool


@pytest.mark.asyncio
@pytest.mark.parametrize(("user_type", "status"), [(None, 401), ("company", 403)])
async def test_export_requires_admin(monkeypatch, pool, user_type, status):
    user = {"id": 7, "user_type": user_type} if user_type else None
    monkeypatch.setitem(app.dependency_overrides, get_current_user_optional, lambda: user)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(EXPORT_URL)

    assert response.status_code == status
    pool.fetch.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", [False, True])
async def test_export_downloads_two_sheets(monkeypatch, pool, empty):
    admin = {"id": 7, "user_type": "admin"}
    monkeypatch.setitem(app.dependency_overrides, get_current_user_optional, lambda: admin)
    pool.fetch.return_value = (
        []
        if empty
        else [
            {
                "section": "company",
                "id": 13,
                "name": "=1+1\ufffe",
                "phone": "+79991234567",
                "contact": "company@example.test",
            },
            {"section": "specialist", "id": 23, "name": "Анна", "phone": None, "contact": "anna@example.test"},
        ]
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(EXPORT_URL)

    assert response.status_code == 200
    assert response.headers["content-type"] == ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert response.headers["content-disposition"] == 'attachment; filename="content-gaps.xlsx"'
    assert response.headers["cache-control"] == "no-store"
    workbook = load_workbook(BytesIO(response.content))
    assert workbook.sheetnames == ["Компании", "Специалисты"]
    companies, specialists = workbook.worksheets
    assert list(companies.values) == [("ID", "Компания", "Телефон", "Email")] + (
        [] if empty else [(13, "=1+1", "+79991234567", "company@example.test")]
    )
    assert list(specialists.values) == [("ID", "Специалист", "Телефон", "Email")] + (
        [] if empty else [(23, "Анна", None, "anna@example.test")]
    )
    if not empty:
        assert companies["B2"].data_type == "s"
    workbook.close()
