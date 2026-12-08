import pytest
from pydantic import ValidationError

from app.config import Settings


def _clear_cap_env(monkeypatch):
    for name in (
        "CAP_SITE_KEY",
        "CAP_SECRET_KEY",
        "CAP_SITE_KEY_FILE",
        "CAP_SECRET_KEY_FILE",
    ):
        monkeypatch.delenv(name, raising=False)


def test_dev_does_not_read_cap_values_from_root_secrets(monkeypatch):
    _clear_cap_env(monkeypatch)
    monkeypatch.setenv("ENV", "dev")

    settings = Settings(_env_file=None)

    assert settings.CAP_SITE_KEY == ""
    assert settings.CAP_SECRET_KEY == ""


def test_prod_requires_explicit_cap_config(monkeypatch):
    _clear_cap_env(monkeypatch)
    monkeypatch.setenv("ENV", "prod")

    with pytest.raises(ValidationError, match="CAP_SITE_KEY and CAP_SECRET_KEY"):
        Settings(_env_file=None)


def test_prod_reads_cap_values_from_explicit_secret_files(monkeypatch, tmp_path):
    site_key_file = tmp_path / "cap_site_key"
    secret_key_file = tmp_path / "cap_secret"
    site_key_file.write_text("prod-site-key", encoding="utf-8")
    secret_key_file.write_text("prod-secret-key", encoding="utf-8")

    _clear_cap_env(monkeypatch)
    monkeypatch.setenv("ENV", "prod")
    # validate_prod_s3_bucket запрещает дев-дефолт 'blagoustroymediadev' в проде,
    # иначе Settings падает на S3_BUCKET раньше, чем дойдёт до проверки CAP-ключей.
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")
    monkeypatch.setenv("CAP_SITE_KEY_FILE", str(site_key_file))
    monkeypatch.setenv("CAP_SECRET_KEY_FILE", str(secret_key_file))

    settings = Settings(_env_file=None)

    assert settings.CAP_SITE_KEY == "prod-site-key"
    assert settings.CAP_SECRET_KEY == "prod-secret-key"


@pytest.mark.parametrize("env", ["staging", "local", "", "dev "])
def test_non_prod_env_rejects_prod_bucket(monkeypatch, env):
    """ENV, который не равен ни production, ни dev, — тоже не боевой контур.

    Раньше проверка стояла на is_dev, и такие значения (staging, пустая строка,
    'dev ' с пробелом из compose/.env) проваливались мимо обеих веток и молча
    получали боевой public-read бакет.
    """
    monkeypatch.setenv("ENV", env)
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")

    with pytest.raises(ValidationError, match="боевой бакет при ENV="):
        Settings(_env_file=None)


def test_prod_env_with_trailing_space_is_still_prod(monkeypatch):
    """'production ' из CRLF-файла обязан остаться продом: иначе боевой бакет
    попадёт под запрет для не-прода и прод просто не поднимется."""
    monkeypatch.setenv("ENV", "production ")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")
    monkeypatch.setenv("CAP_SITE_KEY", "site")
    monkeypatch.setenv("CAP_SECRET_KEY", "secret")

    settings = Settings(_env_file=None)
    assert settings.is_prod is True
    assert settings.S3_BUCKET == "blagoustroymedia"


def test_prod_requires_mobile_hmac_secret(monkeypatch):
    """Прод не стартует без MOBILE_HMAC_SECRET (NEC-465).

    Пустой секрет не проявляется ничем: сервис здоров, а подпись публичных
    мобильных эндпоинтов сходится у любого, кто посчитает HMAC с пустым ключом.
    Ловить это можно только на старте.
    """
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")
    monkeypatch.setenv("CAP_SITE_KEY", "site")
    monkeypatch.setenv("CAP_SECRET_KEY", "secret")
    monkeypatch.setenv("MOBILE_HMAC_SECRET", "")

    with pytest.raises(ValidationError, match="MOBILE_HMAC_SECRET"):
        Settings(_env_file=None)


def test_prod_rejects_short_mobile_hmac_secret(monkeypatch):
    """Обрезанный секрет — тот же негодный секрет, что и пустой."""
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")
    monkeypatch.setenv("CAP_SITE_KEY", "site")
    monkeypatch.setenv("CAP_SECRET_KEY", "secret")
    monkeypatch.setenv("MOBILE_HMAC_SECRET", "short")

    with pytest.raises(ValidationError, match="MOBILE_HMAC_SECRET"):
        Settings(_env_file=None)


def test_prod_rejects_whitespace_only_mobile_hmac_secret(monkeypatch):
    """CRLF-файл даёт непустую строку, но секрета в ней нет."""
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")
    monkeypatch.setenv("CAP_SITE_KEY", "site")
    monkeypatch.setenv("CAP_SECRET_KEY", "secret")
    monkeypatch.setenv("MOBILE_HMAC_SECRET", " " * 40)

    with pytest.raises(ValidationError, match="MOBILE_HMAC_SECRET"):
        Settings(_env_file=None)


def test_dev_starts_without_mobile_hmac_secret(monkeypatch):
    """Локальный запуск без secrets/ остаётся возможным: валидатор только для прода.

    Рантайм при этом всё равно не пропустит запрос — см.
    test_hmac_dependency_rejects_when_secret_not_configured.
    """
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("MOBILE_HMAC_SECRET", "")

    settings = Settings(_env_file=None)

    assert settings.MOBILE_HMAC_SECRET == ""


def test_captcha_disabled_in_dev_by_default(monkeypatch):
    _clear_cap_env(monkeypatch)
    monkeypatch.delenv("CAPTCHA_REQUIRED", raising=False)
    monkeypatch.setenv("ENV", "dev")

    assert Settings(_env_file=None).captcha_enabled is False


def test_captcha_enabled_outside_dev_by_default(monkeypatch):
    """Не-dev контур (staging, пустой ENV) капчу не теряет вместе с продом."""
    _clear_cap_env(monkeypatch)
    monkeypatch.delenv("CAPTCHA_REQUIRED", raising=False)
    monkeypatch.setenv("ENV", "staging")

    assert Settings(_env_file=None).captcha_enabled is True


def test_captcha_can_be_forced_on_in_dev(monkeypatch):
    _clear_cap_env(monkeypatch)
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("CAPTCHA_REQUIRED", "true")

    assert Settings(_env_file=None).captcha_enabled is True


def test_prod_refuses_to_disable_captcha(monkeypatch):
    """Выключатель существует ради dev и не должен доезжать до прода."""
    _clear_cap_env(monkeypatch)
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")
    monkeypatch.setenv("CAP_SITE_KEY", "prod-site-key")
    monkeypatch.setenv("CAP_SECRET_KEY", "prod-secret-key")
    monkeypatch.setenv("CAPTCHA_REQUIRED", "false")

    with pytest.raises(ValidationError, match="CAPTCHA_REQUIRED"):
        Settings(_env_file=None)
