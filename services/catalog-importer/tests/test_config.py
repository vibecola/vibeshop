from pathlib import Path

import pytest
from pydantic import ValidationError

from catalog_importer.config import Settings, _find_secrets_dir


def test_database_url_is_built_from_db_environment(monkeypatch) -> None:
    monkeypatch.setenv("DB_HOST", "postgres")
    monkeypatch.setenv("DB_PORT", "5432")
    monkeypatch.setenv("DB_USER", "catalog user")
    monkeypatch.setenv("DB_PASSWORD", "pa:ss/word")
    monkeypatch.setenv("DB_NAME", "buildshop_db")

    settings = Settings()

    assert (
        settings.database_url
        == "postgresql://catalog%20user:pa%3Ass%2Fword@postgres:5432/buildshop_db"
    )


def test_database_url_prefers_secret_files(tmp_path, monkeypatch) -> None:
    user_file = tmp_path / "user"
    password_file = tmp_path / "password"
    name_file = tmp_path / "name"
    user_file.write_text("catalog_importer", encoding="utf-8")
    password_file.write_text("secret", encoding="utf-8")
    name_file.write_text("buildshop_db", encoding="utf-8")

    monkeypatch.setenv("DB_HOST", "postgres")
    monkeypatch.setenv("DB_PORT", "5432")
    monkeypatch.setenv("DB_USER_FILE", str(user_file))
    monkeypatch.setenv("DB_PASSWORD_FILE", str(password_file))
    monkeypatch.setenv("DB_NAME_FILE", str(name_file))

    settings = Settings()

    assert (
        settings.database_url == "postgresql://catalog_importer:secret@postgres:5432/buildshop_db"
    )


def test_database_url_reads_local_secret_fallbacks(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("catalog_importer.config._SECRETS_DIR", tmp_path)
    (tmp_path / "catalog_importer_db_user.txt").write_text(
        "local_catalog_user",
        encoding="utf-8",
    )
    (tmp_path / "catalog_importer_db_password.txt").write_text(
        "local_secret",
        encoding="utf-8",
    )
    (tmp_path / "db_name.txt").write_text("local_db", encoding="utf-8")

    settings = Settings()

    assert (
        settings.database_url
        == "postgresql://local_catalog_user:local_secret@127.0.0.1:6532/local_db"
    )


def test_find_secrets_dir_handles_container_layout(tmp_path) -> None:
    module_path = tmp_path / "app" / "catalog_importer" / "config.py"
    module_path.parent.mkdir(parents=True)
    module_path.write_text("", encoding="utf-8")

    assert _find_secrets_dir(module_path) == module_path.parent / "secrets"


def test_max_upload_mb_default_is_50() -> None:
    settings = Settings()

    assert settings.max_upload_mb == 50


def test_max_upload_mb_from_env(monkeypatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_MB", "100")

    settings = Settings()

    assert settings.max_upload_mb == 100


def test_upload_dir_path_resolves_relative_to_project_root(monkeypatch) -> None:
    monkeypatch.setenv("UPLOAD_DIR", "var/imports")

    settings = Settings()

    assert settings.upload_dir_path.is_absolute()
    assert settings.upload_dir_path == Path(__file__).resolve().parents[1] / "var" / "imports"


def test_upload_dir_path_preserves_absolute_path(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))

    settings = Settings()

    assert settings.upload_dir_path == tmp_path


def test_api_server_admin_token_prefers_env_over_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("catalog_importer.config._SECRETS_DIR", tmp_path)
    monkeypatch.setenv("API_SERVER_ADMIN_TOKEN", "env-token")
    (tmp_path / "admin_token.txt").write_text("file-token", encoding="utf-8")

    settings = Settings()

    assert settings.resolved_api_server_admin_token == "env-token"


def test_api_server_admin_token_reads_explicit_file(tmp_path, monkeypatch) -> None:
    token_file = tmp_path / "custom-admin-token"
    token_file.write_text("explicit-file-token", encoding="utf-8")
    monkeypatch.delenv("API_SERVER_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("API_SERVER_ADMIN_TOKEN_FILE", str(token_file))

    settings = Settings()

    assert settings.resolved_api_server_admin_token == "explicit-file-token"


def test_api_server_admin_token_reads_admin_token_file_alias(
    tmp_path,
    monkeypatch,
) -> None:
    token_file = tmp_path / "admin-token"
    token_file.write_text("compose-file-token", encoding="utf-8")
    monkeypatch.delenv("API_SERVER_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("API_SERVER_ADMIN_TOKEN_FILE", raising=False)
    monkeypatch.setenv("ADMIN_TOKEN_FILE", str(token_file))

    settings = Settings()

    assert settings.resolved_api_server_admin_token == "compose-file-token"


def test_api_server_admin_token_reads_local_secret_fallback(
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setattr("catalog_importer.config._SECRETS_DIR", tmp_path)
    monkeypatch.delenv("API_SERVER_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("API_SERVER_ADMIN_TOKEN_FILE", raising=False)
    (tmp_path / "admin_token.txt").write_text("local-file-token", encoding="utf-8")

    settings = Settings()

    assert settings.resolved_api_server_admin_token == "local-file-token"


def test_worker_settings_defaults() -> None:
    settings = Settings()
    assert settings.worker_lease_ttl_s == 120
    assert settings.worker_heartbeat_s == 40
    assert settings.worker_reclaim_idle_ms == 300_000
    assert settings.worker_max_attempts == 3
    assert settings.api_batch_size == 200
    assert settings.api_batch_timeout_s == 60.0


def test_image_worker_settings_defaults() -> None:
    settings = Settings()
    assert settings.image_worker_concurrency == 4
    assert settings.image_download_timeout_s == 20.0
    assert settings.image_download_max_mb == 20
    assert settings.image_upload_bucket == "products/imports"


def test_image_worker_settings_from_env(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_WORKER_CONCURRENCY", "8")
    monkeypatch.setenv("IMAGE_DOWNLOAD_TIMEOUT_S", "12.5")
    monkeypatch.setenv("IMAGE_DOWNLOAD_MAX_MB", "64")
    monkeypatch.setenv("IMAGE_UPLOAD_BUCKET", "custom/imports")
    settings = Settings()
    assert settings.image_worker_concurrency == 8
    assert settings.image_download_timeout_s == 12.5
    assert settings.image_download_max_mb == 64
    assert settings.image_upload_bucket == "custom/imports"


def test_s3_settings_defaults(monkeypatch) -> None:
    monkeypatch.setenv("S3_ENDPOINT", "https://s3.example.test")
    settings = Settings()
    assert settings.s3_endpoint == "https://s3.example.test"
    assert settings.s3_region == "ru-central1"
    assert settings.s3_bucket == "blagoustroymediadev"
    assert settings.s3_public_base == (
        "https://s3.example.test/blagoustroymediadev"
    )


def test_s3_settings_prod_bucket_from_env(monkeypatch) -> None:
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.setenv("S3_ENDPOINT", "https://s3.example.test")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")
    settings = Settings()
    assert settings.s3_public_base == (
        "https://s3.example.test/blagoustroymedia"
    )


def test_prod_rejects_dev_bucket(monkeypatch) -> None:
    """Прод не должен подниматься с dev-бакетом (в т.ч. с забытым дефолтом)."""
    monkeypatch.setenv("ENV", "prod")
    monkeypatch.delenv("S3_BUCKET", raising=False)

    with pytest.raises(ValidationError, match="Допустим только боевой бакет"):
        Settings()


def test_dev_rejects_prod_bucket(monkeypatch) -> None:
    """Дев не должен писать картинки в боевой public-read бакет."""
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")

    with pytest.raises(ValidationError, match="боевой бакет при ENV="):
        Settings()


def test_dev_rejects_prod_bucket_case_insensitive(monkeypatch) -> None:
    monkeypatch.setenv("ENV", "DEV")
    monkeypatch.setenv("S3_BUCKET", " BlagoustroyMedia ")

    with pytest.raises(ValidationError, match="боевой бакет при ENV="):
        Settings()


@pytest.mark.parametrize("env", ["staging", "local", "", "dev "])
def test_non_prod_env_rejects_prod_bucket(monkeypatch, env) -> None:
    """ENV, который не равен ни prod, ни dev, — тоже не боевой контур.

    Раньше проверка стояла на is_dev, и такие значения (staging, пустая строка,
    'dev ' с пробелом из compose/.env) проваливались мимо обеих веток и молча
    получали боевой бакет — то есть image_worker писал бы картинки в прод.
    """
    monkeypatch.setenv("ENV", env)
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")

    with pytest.raises(ValidationError, match="боевой бакет при ENV="):
        Settings()


def test_prod_env_with_trailing_space_is_still_prod(monkeypatch) -> None:
    """'prod ' из CRLF-файла/compose обязан остаться продом, иначе боевой бакет
    отвергнут и прод не поднимется."""
    monkeypatch.setenv("ENV", "prod ")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymedia")

    assert Settings().s3_bucket == "blagoustroymedia"


def test_dev_accepts_dev_bucket(monkeypatch) -> None:
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("S3_BUCKET", "blagoustroymediadev")

    assert Settings().s3_bucket == "blagoustroymediadev"


def test_scheduler_settings_defaults() -> None:
    settings = Settings()
    assert settings.feed_fetch_timeout_s == 120
    assert settings.scheduler_tick_s == 60
    assert settings.scheduler_enabled is True


def test_scheduler_settings_from_env(monkeypatch) -> None:
    monkeypatch.setenv("FEED_FETCH_TIMEOUT_S", "200")
    monkeypatch.setenv("SCHEDULER_TICK_S", "30")
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    settings = Settings()
    assert settings.feed_fetch_timeout_s == 200
    assert settings.scheduler_tick_s == 30
    assert settings.scheduler_enabled is False


def test_google_drive_settings_defaults() -> None:
    settings = Settings()
    assert settings.google_drive_timeout_s == 120
    assert settings.google_drive_max_entries == 10_000
    assert settings.google_drive_max_total_mb == 3072
    assert settings.google_drive_max_file_mb == 64
    assert settings.google_drive_max_depth == 16


def test_google_drive_api_key_reads_local_secret_fallback(
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setattr("catalog_importer.config._SECRETS_DIR", tmp_path)
    (tmp_path / "google_drive_api.txt").write_text("drive-secret\n", encoding="utf-8")

    assert Settings().resolved_google_drive_api_key == "drive-secret"


def test_google_drive_api_key_prefers_explicit_file(tmp_path, monkeypatch) -> None:
    fallback = tmp_path / "google_drive_api.txt"
    explicit = tmp_path / "custom-drive-key"
    fallback.write_text("fallback", encoding="utf-8")
    explicit.write_text("explicit", encoding="utf-8")
    monkeypatch.setattr("catalog_importer.config._SECRETS_DIR", tmp_path)
    monkeypatch.setenv("GOOGLE_DRIVE_API_KEY_FILE", str(explicit))

    assert Settings().resolved_google_drive_api_key == "explicit"


def test_worker_settings_from_env(monkeypatch) -> None:
    monkeypatch.setenv("WORKER_LEASE_TTL_S", "60")
    monkeypatch.setenv("WORKER_HEARTBEAT_S", "20")
    monkeypatch.setenv("WORKER_RECLAIM_IDLE_MS", "180000")
    monkeypatch.setenv("WORKER_MAX_ATTEMPTS", "5")
    monkeypatch.setenv("API_BATCH_SIZE", "100")
    monkeypatch.setenv("API_BATCH_TIMEOUT_S", "30")
    settings = Settings()
    assert settings.worker_lease_ttl_s == 60
    assert settings.worker_heartbeat_s == 20
    assert settings.worker_reclaim_idle_ms == 180_000
    assert settings.worker_max_attempts == 5
    assert settings.api_batch_size == 100
    assert settings.api_batch_timeout_s == 30.0


# ── Учётные данные Transistor (дилерский кабинет Arlight) ─────────────────


def test_transistor_credentials_read_local_secret_fallback(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("catalog_importer.config._SECRETS_DIR", tmp_path)
    (tmp_path / "transistor_login.txt").write_text("dealer@example.com\n", encoding="utf-8")
    (tmp_path / "transistor_password.txt").write_text("s3cret\n", encoding="utf-8")

    settings = Settings()

    assert settings.resolved_transistor_login == "dealer@example.com"
    assert settings.resolved_transistor_password == "s3cret"


def test_transistor_credentials_are_empty_when_not_configured(tmp_path, monkeypatch) -> None:
    """Пустые учётные данные — не ошибка старта.

    Сервис поднимается и без них: парсер выдан не всем, а падать целиком из-за
    одного поставщика нельзя. Отказ должен случиться там, где логин
    понадобился, и назвать себя.
    """
    monkeypatch.setattr("catalog_importer.config._SECRETS_DIR", tmp_path)

    assert Settings().resolved_transistor_login == ""
    assert Settings().resolved_transistor_password == ""


def test_feed_size_limit_is_separate_from_the_upload_limit() -> None:
    """Фид качается по ссылке в файл, загрузка идёт формой через nginx.

    Выгрузка Transistor — 112 МБ, и держать под неё общий потолок загрузки
    значило бы разрешить такой же файл присылать формой, чего nginx всё равно
    не пропустит (20m на /api/).
    """
    settings = Settings()

    assert settings.max_upload_mb == 50
    assert settings.feed_max_mb >= 128


def test_feed_size_limit_is_tunable(monkeypatch) -> None:
    monkeypatch.setenv("FEED_MAX_MB", "512")

    assert Settings().feed_max_mb == 512
