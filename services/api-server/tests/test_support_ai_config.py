from app.config import Settings


def _settings(**overrides) -> Settings:
    base = {"JWT_SECRET_KEY": "x", "ADMIN_TOKEN": "y", "DB_PASSWORD": "z"}
    base.update(overrides)
    return Settings(**base)


def test_freeneuro_request_timeout_default():
    assert _settings().FREENEURO_REQUEST_TIMEOUT_SECONDS == 30.0


def test_integrations_base_url_default():
    assert _settings().INTEGRATIONS_BASE_URL == "http://127.0.0.1:8097"
