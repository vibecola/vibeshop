"""Тесты чистых функций видимости Typesense (app/typesense/visibility.py)."""
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.typesense.visibility import video_post_is_public


def test_video_post_is_public_requires_ready_verified_active():
    assert video_post_is_public({"status": "ready", "is_verified": True, "is_active": True})
    assert not video_post_is_public({"status": "queued", "is_verified": True, "is_active": True})
    assert not video_post_is_public({"status": "ready", "is_verified": False, "is_active": True})
    assert not video_post_is_public({"status": "ready", "is_verified": True, "is_active": False})
