import pytest
from pydantic import ValidationError

from app.models.oauth import EmailLoginInitResponse, EmailLoginRequest, EmailLoginVerifyRequest


def test_email_login_request_validates_email():
    m = EmailLoginRequest(email="User@Example.com")
    assert m.email  # normalized by validate_email
    assert m.device_id is None
    assert m.platform is None


def test_email_login_request_rejects_bad_email():
    with pytest.raises(ValidationError):
        EmailLoginRequest(email="not-an-email")


def test_init_response_shape():
    r = EmailLoginInitResponse(session_id="s", expires_in=900, retry_after=60)
    assert r.session_id == "s"
    assert r.expires_in == 900
    assert r.retry_after == 60


def test_verify_request_accepts_six_digit_code():
    r = EmailLoginVerifyRequest(session_id="s", code="123456")
    assert r.code == "123456"


@pytest.mark.parametrize("bad_code", ["12345", "1234567", "12345a", "abcdef", ""])
def test_verify_request_rejects_non_six_digit_code(bad_code):
    with pytest.raises(ValidationError):
        EmailLoginVerifyRequest(session_id="s", code=bad_code)
