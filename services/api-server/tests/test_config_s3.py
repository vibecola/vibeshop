import pytest
from pydantic import ValidationError

from app.config import Settings


def _prod_without_s3_keys(monkeypatch):
    """Прод-окружение с валидной капчей, но без ключей S3.

    S3-поля не исключены из локального fallback (secrets/ в корне монорепо),
    поэтому пустоту приходится задавать через *_FILE на несуществующий путь:
    заданный путь отключает fallback, а отсутствующий файл оставляет ключ пустым —
    ровно как в контейнере, где каталога secrets/ нет.
    """
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("CAP_SITE_KEY", "site")
    monkeypatch.setenv("CAP_SECRET_KEY", "secret")
    monkeypatch.setenv("S3_ACCESS_KEY_FILE", "/nonexistent/s3_access_key")
    monkeypatch.setenv("S3_SECRET_KEY_FILE", "/nonexistent/s3_secret_key")
    for name in ("S3_ACCESS_KEY", "S3_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_prod_without_s3_keys_fails_fast(monkeypatch):
    _prod_without_s3_keys(monkeypatch)

    with pytest.raises(ValidationError, match="S3_ACCESS_KEY and S3_SECRET_KEY"):
        Settings(_env_file=None)


def test_prod_reads_s3_keys_from_explicit_secret_files(monkeypatch, tmp_path):
    access = tmp_path / "s3_access_key"
    secret = tmp_path / "s3_secret_key"
    access.write_text("YCAJEtest", encoding="utf-8")
    secret.write_text("YCMtest", encoding="utf-8")

    _prod_without_s3_keys(monkeypatch)
    monkeypatch.setenv("S3_ACCESS_KEY_FILE", str(access))
    monkeypatch.setenv("S3_SECRET_KEY_FILE", str(secret))
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")

    settings = Settings(_env_file=None)

    assert settings.S3_ACCESS_KEY == "YCAJEtest"
    assert settings.S3_SECRET_KEY == "YCMtest"


def test_dev_starts_without_s3_keys(monkeypatch):
    """Дев должен подниматься без ключей — иначе локальная разработка встанет."""
    _prod_without_s3_keys(monkeypatch)
    monkeypatch.setenv("ENV", "dev")

    settings = Settings(_env_file=None)

    assert settings.S3_ACCESS_KEY == ""


def test_s3_public_base_dev_default(monkeypatch):
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("S3_ENDPOINT", "https://s3.example.test")
    monkeypatch.delenv("S3_BUCKET", raising=False)
    s = Settings(_env_file=None)
    assert s.S3_BUCKET == "blagoustroymediadev"
    assert s.S3_PUBLIC_BASE == "https://s3.example.test/blagoustroymediadev"


def test_s3_public_base_prod_override(monkeypatch, tmp_path):
    access = tmp_path / "s3_access_key"
    secret = tmp_path / "s3_secret_key"
    access.write_text("YCAJEtest", encoding="utf-8")
    secret.write_text("YCMtest", encoding="utf-8")
    _prod_without_s3_keys(monkeypatch)
    monkeypatch.setenv("S3_ACCESS_KEY_FILE", str(access))
    monkeypatch.setenv("S3_SECRET_KEY_FILE", str(secret))
    monkeypatch.setenv("S3_ENDPOINT", "https://s3.example.test")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")
    s = Settings(_env_file=None)
    assert s.S3_PUBLIC_BASE == "https://s3.example.test/blagoustroymedia"


def test_dev_rejects_prod_bucket(monkeypatch):
    """Дев не должен подниматься с боевым бакетом — иначе пишет в прод-хранилище."""
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")

    with pytest.raises(ValidationError, match="боевой бакет при ENV="):
        Settings(_env_file=None)


def test_dev_rejects_prod_bucket_case_insensitive(monkeypatch):
    monkeypatch.setenv("ENV", "DEV")
    monkeypatch.setenv("S3_BUCKET", " BlagoustroyMedia ")

    with pytest.raises(ValidationError, match="боевой бакет при ENV="):
        Settings(_env_file=None)


def test_dev_accepts_dev_bucket(monkeypatch):
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymediadev")

    assert Settings(_env_file=None).S3_BUCKET == "blagoustroymediadev"


def test_prod_rejects_dev_bucket(monkeypatch, tmp_path):
    """Прод не должен подниматься с dev-бакетом (в т.ч. с забытым дефолтом)."""
    access = tmp_path / "s3_access_key"
    secret = tmp_path / "s3_secret_key"
    access.write_text("YCAJEtest", encoding="utf-8")
    secret.write_text("YCMtest", encoding="utf-8")
    _prod_without_s3_keys(monkeypatch)
    monkeypatch.setenv("S3_ACCESS_KEY_FILE", str(access))
    monkeypatch.setenv("S3_SECRET_KEY_FILE", str(secret))
    monkeypatch.setenv("S3_BUCKET", "blagoustroymediadev")

    with pytest.raises(ValidationError, match="blagoustroymedia"):
        Settings(_env_file=None)


def test_prod_accepts_prod_bucket(monkeypatch, tmp_path):
    access = tmp_path / "s3_access_key"
    secret = tmp_path / "s3_secret_key"
    access.write_text("YCAJEtest", encoding="utf-8")
    secret.write_text("YCMtest", encoding="utf-8")
    _prod_without_s3_keys(monkeypatch)
    monkeypatch.setenv("S3_ACCESS_KEY_FILE", str(access))
    monkeypatch.setenv("S3_SECRET_KEY_FILE", str(secret))
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")

    settings = Settings(_env_file=None)

    assert settings.S3_BUCKET == "blagoustroymedia"
