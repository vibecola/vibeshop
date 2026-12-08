# tests/test_security_utils.py
from app.utils.security import generate_refresh_token, generate_session_token, hash_token


def test_generate_session_token_length():
    assert len(generate_session_token()) >= 40


def test_generate_session_token_unique():
    assert generate_session_token() != generate_session_token()


def test_generate_refresh_token_longer():
    assert len(generate_refresh_token()) > len(generate_session_token())


def test_hash_token_deterministic():
    raw = "some_token"
    assert hash_token(raw) == hash_token(raw)


def test_hash_token_hex_64chars():
    result = hash_token("test")
    assert len(result) == 64
    int(result, 16)


def test_hash_token_different_inputs():
    assert hash_token("abc") != hash_token("def")
