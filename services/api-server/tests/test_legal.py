import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Setup paths
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import get_db_pool
from app.main import app

# --- Fixtures ---
mock_pool = MagicMock()
mock_pool.close = AsyncMock()

async def mock_connect_db():
    return mock_pool

@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    with patch("app.main.connect_db", mock_connect_db):
        with patch("app.main.create_redis_pool", AsyncMock()):
            with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()

# --- Tests ---

@pytest.mark.parametrize("document", ["privacy-policy", "user-agreement"])
@pytest.mark.parametrize("fmt", ["markdown", "text"])
def test_get_legal_document(client, document, fmt):
    """Each document is served in each format with the expected fields."""
    response = client.get(f"/api/legal/{document}?format={fmt}")
    assert response.status_code == 200
    data = response.json()
    assert data["document"] == document
    assert data["format"] == fmt
    assert isinstance(data["content"], str) and data["content"]
    assert data["effective_date"]

def test_default_format_is_markdown(client):
    """format defaults to markdown when omitted."""
    response = client.get("/api/legal/privacy-policy")
    assert response.status_code == 200
    assert response.json()["format"] == "markdown"

def test_unknown_document_returns_422(client):
    """Unknown document slug fails enum validation."""
    response = client.get("/api/legal/does-not-exist")
    assert response.status_code == 422

def test_invalid_format_returns_422(client):
    """Unknown format fails enum validation."""
    response = client.get("/api/legal/privacy-policy?format=pdf")
    assert response.status_code == 422
