"""Сравнение машинных токенов (NEC-472, NEC-479)."""
import pytest
from fastapi import HTTPException

from app.utils.token_compare import tokens_match


def test_matching_tokens():
    assert tokens_match("s3cret", "s3cret") is True


def test_different_tokens():
    assert tokens_match("s3cret", "other") is False


@pytest.mark.parametrize(
    "provided,expected",
    [
        ("", "s3cret"),
        (None, "s3cret"),
        ("s3cret", ""),
        ("s3cret", None),
        ("", ""),
        (None, None),
    ],
)
def test_empty_never_matches(provided, expected):
    """Не смонтировавшийся секрет не должен открывать ручку всем подряд."""
    assert tokens_match(provided, expected) is False


@pytest.mark.parametrize("provided", ["привет", "s3cretÿ", "🙂"])
def test_non_ascii_returns_false_not_typeerror(provided):
    """L-8: compare_digest на str падает TypeError'ом — сравниваем в байтах."""
    assert tokens_match(provided, "s3cret") is False


def test_non_ascii_expected_still_compares():
    """Не-ASCII с обеих сторон — валидное сравнение, а не исключение."""
    assert tokens_match("парольчик", "парольчик") is True
    assert tokens_match("парольчик", "парольчиk") is False


def test_internal_router_rejects_non_ascii_admin_token():
    """Та же гарантия на реальной зависимости: 403, а не необработанный TypeError."""
    from app.config import settings
    from app.routers.internal import _require_admin_token

    original = settings.ADMIN_TOKEN
    settings.ADMIN_TOKEN = "test-admin-token"
    try:
        with pytest.raises(HTTPException) as exc:
            _require_admin_token(x_admin_token="привет")
        assert exc.value.status_code == 403

        assert _require_admin_token(x_admin_token="test-admin-token") is None
    finally:
        settings.ADMIN_TOKEN = original
