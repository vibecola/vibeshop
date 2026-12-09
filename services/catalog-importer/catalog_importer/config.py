import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from catalog_importer.services.google_drive import GoogleDriveLimits

# В режиме разработки конфиг и dev-секреты читаются из .env. На проде (ENV=prod)
# .env не используется вообще: значения берутся из окружения docker-compose и
# Docker secrets через *_FILE. Так dev-настройки не могут протечь в прод.
_PRODUCTION_ENVS = {"prod", "production"}
_IS_PROD = os.getenv("ENV", "").lower() == "prod"
_ENV_FILE = None if _IS_PROD else ".env"
# Боевой бакет S3: писать в него можно только из прода, а прод — только в него.
_PROD_S3_BUCKET = "blagoustroymedia"


def _find_secrets_dir(module_path: Path) -> Path:
    resolved = module_path.resolve()
    for parent in resolved.parents:
        candidate = parent / "secrets"
        if candidate.is_dir():
            return candidate
    return resolved.parent / "secrets"


_SECRETS_DIR = _find_secrets_dir(Path(__file__))
_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def resolve_project_path(path: str | Path) -> Path:
    value = Path(path)
    if value.is_absolute() or value.anchor:
        return value
    return (_PROJECT_ROOT / value).resolve()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    service_name: str = "catalog-importer"
    # Sentry/GlitchTip (NEC-589). Пустой DSN — отчёты выключены (локальный
    # запуск, тесты). release вшивается в образ при сборке, как у api-server.
    sentry_dsn: str = ""
    sentry_release: str = ""
    sentry_traces_sample_rate: float = 0.1
    # dev — локальная разработка, prod/production — боевой контур.
    env: str = "dev"
    db_host: str = "127.0.0.1"
    db_port: int = 6532
    db_user: str = "catalog_importer"
    db_password: str = ""
    db_name: str = "buildshop_db"
    db_user_file: str | None = None
    db_password_file: str | None = None
    db_name_file: str | None = None
    redis_url: str = "redis://localhost:6379/0"
    api_server_url: str = "http://localhost:8000"
    api_server_admin_token: str | None = None
    api_server_admin_token_file: str | None = None
    admin_token_file: str | None = None
    # S3 (Yandex Object Storage) — заменяет MediaBucket.
    # dev: bucket blagoustroymediadev, прод задаёт S3_BUCKET=blagoustroymedia.
    s3_endpoint: str = ""
    s3_region: str = "ru-central1"
    s3_bucket: str = "blagoustroymediadev"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_access_key_file: str | None = None
    s3_secret_key_file: str | None = None
    import_stream_name: str = "catalog_import:imports"
    image_stream_name: str = "catalog_import:images"
    worker_consumer_group: str = "catalog-importer-workers"
    image_worker_consumer_group: str = "catalog-importer-image-workers"
    upload_dir: str = "var/imports"
    max_upload_mb: int = 50
    # Потолок тела фида. Отдельно от загрузки формой: фид приезжает по ссылке
    # прямо в файл на диске, а форму режет ещё и nginx (20m на /api/). Выгрузка
    # Transistor весит 112 МБ, и общий потолок под неё разрешил бы присылать
    # такой же файл формой — чего приёмка всё равно не пропустит.
    feed_max_mb: int = 256
    worker_lease_ttl_s: int = 120
    worker_heartbeat_s: int = 40
    worker_reclaim_idle_ms: int = 300_000
    image_task_lease_ttl_s: int = 10
    image_task_heartbeat_s: int = 3
    image_worker_reclaim_idle_ms: int = 10_000
    # Не каждый круг начинать с pending-списка: неподтверждаемое сообщение
    # иначе держит всю очередь (`stream_consumer.claim_or_read`).
    image_worker_claim_every: int = 20
    # Сверка очереди с базой: как часто спрашивать и что считать отстоявшимся.
    # Считается только на пустом стриме, поэтому дёшево (`image_reconcile.py`).
    image_reconcile_every_s: int = 60
    image_reconcile_stale_s: int = 120
    image_reconcile_batch: int = 2000
    # Ворота перед очередью, пока api-server недоступен (выкат, перезапуск).
    api_gate_poll_s: float = 3.0
    api_gate_max_poll_s: float = 30.0
    image_worker_concurrency: int = 4
    image_download_timeout_s: float = 20.0
    image_download_max_mb: int = 20
    image_upload_bucket: str = "products/imports"
    worker_max_attempts: int = 3
    api_batch_size: int = 200
    api_batch_timeout_s: float = 60.0
    image_tasks_retention_days: int = 30
    # Через сколько дней после завершения задачи ленты её исходный файл
    # сжимается (`services/cleanup.py`). 0 — не сжимать.
    feed_source_compress_after_days: int = 1
    feed_fetch_timeout_s: int = 120
    scheduler_tick_s: int = 60
    scheduler_enabled: bool = True
    google_drive_api_key: str = ""
    google_drive_api_key_file: str | None = None
    google_drive_sa_file: str | None = None
    google_drive_timeout_s: int = 120
    google_drive_max_entries: int = 10_000
    google_drive_max_total_mb: int = 3072
    google_drive_max_file_mb: int = 64
    google_drive_max_depth: int = 16

    # Дилерский кабинет Transistor (Arlight): и выгрузка, и все файлы к ней
    # закрыты авторизацией, один аккаунт на весь сервис. Пустые значения — не
    # ошибка старта: парсер выдан не всем компаниям, и падать целиком из-за
    # одного поставщика нельзя; отказ случается там, где логин понадобился.
    transistor_login: str = ""
    transistor_login_file: str | None = None
    transistor_password: str = ""
    transistor_password_file: str | None = None

    @property
    def is_prod(self) -> bool:
        # strip обязателен: ENV из compose/.env легко приезжает с пробелом или
        # \r (CRLF-файл), а "prod " мимо сравнения делает контур «не продом».
        return self.env.strip().lower() in _PRODUCTION_ENVS

    @property
    def is_dev(self) -> bool:
        return self.env.strip().lower() == "dev"

    @model_validator(mode="after")
    def validate_s3_bucket_matches_env(self):
        """Не дать воркеру писать картинки не в тот бакет.

        image_worker заливает скачанные изображения в S3 сам, поэтому перепутанный
        бакет — не косметика: из прода файлы уйдут в dev-хранилище (а ссылки в
        прод-БД будут вести в бакет, который чистят когда угодно), из dev тестовые
        картинки попадут в боевой public-read бакет. Ключи контент-адресные, так
        что задним числом такие объекты не отличить — падаем на старте.
        Проверка зеркалит validate_prod_s3_bucket/validate_dev_s3_bucket в api-server.
        """
        bucket = self.s3_bucket.strip().lower()
        if self.is_prod and bucket != _PROD_S3_BUCKET:
            raise ValueError(
                f"S3_BUCKET={self.s3_bucket!r} в production. "
                f"Допустим только боевой бакет {_PROD_S3_BUCKET!r} "
                f"(задайте S3_BUCKET={_PROD_S3_BUCKET})."
            )
        # Условие именно «не прод», а не «dev»: ENV=staging / local / пустой —
        # это тоже не боевой контур, но под проверкой на is_dev они проваливались
        # мимо обеих веток и получали боевой бакет.
        if not self.is_prod and bucket == _PROD_S3_BUCKET:
            raise ValueError(
                f"S3_BUCKET={_PROD_S3_BUCKET} — боевой бакет при ENV={self.env!r}. "
                "Используйте blagoustroymediadev или задайте ENV=prod."
            )
        return self

    @property
    def upload_dir_path(self) -> Path:
        return resolve_project_path(self.upload_dir)

    @property
    def database_url(self) -> str:
        user = self._read_value_or_file(
            self.db_user,
            "catalog_importer",
            self.db_user_file,
            _SECRETS_DIR / "catalog_importer_db_user.txt",
        )
        password = self._read_value_or_file(
            self.db_password,
            "",
            self.db_password_file,
            _SECRETS_DIR / "catalog_importer_db_password.txt",
        )
        name = self._read_value_or_file(
            self.db_name,
            "buildshop_db",
            self.db_name_file,
            _SECRETS_DIR / "db_name.txt",
        )

        return (
            f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}"
            f"@{self.db_host}:{self.db_port}/{quote(name, safe='')}"
        )

    @property
    def s3_public_base(self) -> str:
        """Публичный префикс URL файлов: {endpoint}/{bucket} (без trailing slash)."""
        return f"{self.s3_endpoint.rstrip('/')}/{self.s3_bucket}"

    @property
    def resolved_s3_access_key(self) -> str:
        return self._read_value_or_file(
            self.s3_access_key,
            "",
            self.s3_access_key_file,
            _SECRETS_DIR / "s3_access_key.txt",
        )

    @property
    def resolved_s3_secret_key(self) -> str:
        return self._read_value_or_file(
            self.s3_secret_key,
            "",
            self.s3_secret_key_file,
            _SECRETS_DIR / "s3_secret_key.txt",
        )

    @property
    def resolved_transistor_login(self) -> str:
        return self._read_value_or_file(
            self.transistor_login,
            "",
            self.transistor_login_file,
            _SECRETS_DIR / "transistor_login.txt",
        )

    @property
    def resolved_transistor_password(self) -> str:
        return self._read_value_or_file(
            self.transistor_password,
            "",
            self.transistor_password_file,
            _SECRETS_DIR / "transistor_password.txt",
        )

    @property
    def resolved_api_server_admin_token(self) -> str:
        return self._read_value_or_file(
            self.api_server_admin_token or "",
            "",
            self.api_server_admin_token_file or self.admin_token_file,
            _SECRETS_DIR / "admin_token.txt",
        )

    @property
    def resolved_google_drive_api_key(self) -> str:
        return self._read_value_or_file(
            self.google_drive_api_key,
            "",
            self.google_drive_api_key_file,
            _SECRETS_DIR / "google_drive_api.txt",
        )

    @property
    def resolved_google_drive_sa_file(self) -> str | None:
        """Путь к ключу service account, если он вообще есть на диске.

        Ключ приоритетнее api-key: у авторизованных запросов квоты считаются
        на аккаунт, а не на IP, и Drive не рубит пакетную выкачку картинок.
        """
        candidates = [
            Path(self.google_drive_sa_file) if self.google_drive_sa_file else None,
            _SECRETS_DIR / "google_drive_sa.json",
        ]
        for path in candidates:
            if path is not None and path.is_file():
                return str(path)
        return None

    @property
    def google_drive_limits(self) -> GoogleDriveLimits:
        return GoogleDriveLimits(
            max_entries=self.google_drive_max_entries,
            max_total_bytes=self.google_drive_max_total_mb * 1024 * 1024,
            max_file_bytes=self.google_drive_max_file_mb * 1024 * 1024,
            max_depth=self.google_drive_max_depth,
        )

    @staticmethod
    def _read_value_or_file(
        value: str,
        default_value: str,
        file_path: str | None,
        fallback_path: Path,
    ) -> str:
        if file_path:
            path = Path(file_path)
            if path.exists():
                return path.read_text(encoding="utf-8").strip()

        if value != default_value:
            return value

        if fallback_path.exists():
            return fallback_path.read_text(encoding="utf-8").strip()

        if value:
            return value

        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
