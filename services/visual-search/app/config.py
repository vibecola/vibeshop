"""Конфиг visual-search. ENV с поддержкой *_FILE (docker secrets), как в api-server."""
import os


def _read(name: str, default: str | None = None) -> str | None:
    """Прочитать переменную из ENV или из файла ENV{name}_FILE (docker secret)."""
    file_var = os.environ.get(f"{name}_FILE")
    if file_var and os.path.exists(file_var):
        with open(file_var) as f:
            return f.read().strip()
    return os.environ.get(name, default)


# --- Медиа (индексатор читает файлы напрямую с общего volume frontend-static) ---
# image_url в БД относительный ("/static/mediabucket/..."); файлы примонтированы
# сюда (:ro). Полный путь = MEDIA_ROOT + image_url.removeprefix(MEDIA_URL_PREFIX).
MEDIA_ROOT = os.environ.get("MEDIA_ROOT", "/app/static")
MEDIA_URL_PREFIX = os.environ.get("MEDIA_URL_PREFIX", "/static")

# --- Модель / инференс ---
ONNX_PATH = os.environ.get("ONNX_PATH", "models/dinov3_vits16.onnx")
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "dinov3-vits16")
INTRA_OP_THREADS = int(os.environ.get("INTRA_OP_THREADS", "2"))  # query path
GRPC_PORT = int(os.environ.get("GRPC_PORT", "50061"))

# --- Redis Stream (индексатор) ---
REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")
EMBED_STREAM = os.environ.get("EMBED_STREAM", "visual_search:embed_jobs")
EMBED_GROUP = os.environ.get("EMBED_GROUP", "indexer")
EMBED_CONSUMER = os.environ.get("EMBED_CONSUMER", "worker-1")

# --- БД (роль visual_search, узкие гранты — см. bootstrap.sql) ---
DB_HOST = os.environ.get("DB_HOST", "postgres")
DB_PORT = os.environ.get("DB_PORT", "5432")
DB_DSN = (
    f"postgresql://{_read('DB_USER', 'visual_search')}:{_read('DB_PASSWORD')}"
    f"@{DB_HOST}:{DB_PORT}"
    f"/{_read('DB_NAME')}"
)
