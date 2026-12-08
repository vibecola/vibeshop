from datetime import UTC, datetime
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api_versions import build_web
from app.database import get_db_pool
from app.utils.security import get_current_user_optional

URL = "/admin/photo-generation/jobs"
NOW = datetime(2026, 12, 4, tzinfo=UTC)


def test_history_requires_admin_and_paginates():
    app = FastAPI()
    app.include_router(build_web())
    pool = AsyncMock()
    row = {
        "generation_type": "tryon",
        "status": "completed",
        "created_at": NOW,
        "thumbnail_url": "/thumbnail.webp",
    }
    pool.fetch.return_value = [{"id": 8, **row}, {"id": 7, **row}]
    app.dependency_overrides[get_db_pool] = lambda: pool
    app.dependency_overrides[get_current_user_optional] = lambda: None

    with TestClient(app) as client:
        assert client.get(URL).status_code == 401
        assert client.get(f"{URL}/8").status_code == 401
        app.dependency_overrides[get_current_user_optional] = lambda: {"user_type": "company"}
        assert client.get(URL).status_code == 403
        app.dependency_overrides[get_current_user_optional] = lambda: {"user_type": "admin"}
        response = client.get(
            URL, params={"limit": 1, "before_id": 9, "generation_type": "tryon", "status": "completed"}
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["next_before_id"] == "8"
        assert [item["id"] for item in response.json()["items"]] == ["8"]
        assert pool.fetch.await_args.args[1:] == (None, 9, "tryon", "completed", 2)
        assert client.get(f"{URL}?id=9223372036854775808").status_code == 422


def test_history_detail_renders_snapshot_and_protects_deleted_media():
    app = FastAPI()
    app.include_router(build_web())
    pool = AsyncMock()
    snapshot = {
        "model": "image-model",
        "images": [
            {"role": "source", "url": "/source.jpg"},
            {"role": "markup", "url": "/markup.jpg"},
            {"role": "reference", "url": "/product.jpg"},
        ],
    }
    row = {
        "id": 8,
        "generation_type": "tryon",
        "status": "completed",
        "created_at": NOW,
        "thumbnail_url": "/thumbnail.webp",
        "result_url": "/result.webp",
        "result_deleted": False,
        "mode": "interior",
        "resolved_prompt": "First line\nSecond line",
        "provider_request_id": "task-1",
        "meta": {
            "source_image_url": "/source.jpg",
            "provider_input": snapshot,
            "placements": [{"product_id": 41}],
        },
    }
    pool.fetchrow.return_value = row
    pool.fetch.return_value = [{"id": 41, "name": "Кресло", "image_url": "/catalog.jpg"}]
    app.dependency_overrides[get_db_pool] = lambda: pool
    app.dependency_overrides[get_current_user_optional] = lambda: {"user_type": "admin"}

    with TestClient(app) as client:
        response = client.get(f"{URL}/8")
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["prompt"] == row["resolved_prompt"]
        assert response.json()["prompt_submitted"] is True
        assert response.json()["model"] == snapshot["model"]
        assert [item["role"] for item in response.json()["inputs"]] == [
            "source", "markup", "reference",
        ]
        assert response.json()["tryon_products"] == [
            {"product_id": 41, "name": "Кресло", "image_url": "/product.jpg", "input_index": 2},
        ]

        pool.fetchrow.return_value = {
            **row,
            "meta": {
                "source_image_url": "/source.jpg",
                "placements": [{"product_id": 41}, {"product_id": 29}, {"product_id": 41}],
            },
            "provider_request_id": None,
        }
        legacy = client.get(f"{URL}/8").json()
        assert legacy["prompt_submitted"] is False
        assert legacy["inputs_complete"] is False
        assert [item["role"] for item in legacy["inputs"]] == ["source"]
        assert legacy["tryon_products"] == [
            {"product_id": 41, "name": "Кресло", "image_url": "/catalog.jpg", "input_index": None},
            {"product_id": 29, "name": None, "image_url": None, "input_index": None},
            {"product_id": 41, "name": "Кресло", "image_url": "/catalog.jpg", "input_index": None},
        ]

        pool.fetchrow.return_value["meta"]["provider_input"] = snapshot
        incomplete = client.get(f"{URL}/8").json()
        assert incomplete["tryon_products"] == legacy["tryon_products"]
        assert incomplete["inputs"][-1] == {"role": "reference", "url": "/product.jpg"}

        pool.fetchrow.return_value["meta"]["provider_input"] = {
            **snapshot,
            "images": [*snapshot["images"], {"role": "reference", "url": "/second.jpg"}],
        }
        repeated = client.get(f"{URL}/8").json()["tryon_products"]
        assert [(product["product_id"], product["input_index"]) for product in repeated] == [
            (41, 2), (29, 3), (41, 2),
        ]
        assert [product["image_url"] for product in repeated] == [
            "/product.jpg", "/second.jpg", "/product.jpg",
        ]

        pool.fetchrow.return_value = {**row, "result_deleted": True}
        deleted = client.get(f"{URL}/8").json()
        assert deleted["inputs"] == []
        assert deleted["tryon_products"] == []
        assert deleted["result_url"] is None
        assert deleted["thumbnail_url"] is None

        pool.fetchrow.return_value = None
        assert client.get(f"{URL}/9").status_code == 404
