"""Настройка CORS на бакете S3 — нужна для видео-постов.

Зачем. Все остальные файлы проекта загружаются через api-server, поэтому браузер
ходит только на свой домен и CORS не участвует. У видео две операции, где
браузер обращается к бакету НАПРЯМУЮ:

  * загрузка — presigned POST на `{S3_ENDPOINT}/{S3_BUCKET}` (см. VIDEO_POSTS_API.md);
  * воспроизведение через hls.js — плейлисты и сегменты тянутся XHR'ом.

Без правила браузер отклонит и то, и другое: заливка упадёт на preflight,
а плеер — на первом сегменте (в Safari нативный HLS сыграет, в Chrome нет,
и это ровно то расхождение, на котором легко потерять час).

`ExposeHeaders: ETag` — S3 возвращает ETag на успешную заливку; без него
заголовок не виден JS. Читаем мы его не всегда, но диагностировать «залилось
или нет» без него нельзя.

Использование:
    uv run python -m scripts.setup_s3_cors                    # показать текущий CORS
    uv run python -m scripts.setup_s3_cors --apply            # записать правило
    uv run python -m scripts.setup_s3_cors --apply --origin https://erablaga.ru
"""
import argparse
import asyncio

import aioboto3
from botocore.exceptions import ClientError

from app.config import settings

# Дефолт для локальной разработки. Прод-домены передаются флагом --origin;
# звёздочку не ставим по умолчанию: бакет публичный на чтение, но разрешать
# запись-подпись с любого origin незачем.
DEFAULT_ORIGINS = [
    "http://127.0.0.1:8001",
    "http://localhost:8001",
]


def _session():
    return aioboto3.Session(
        aws_access_key_id=settings.S3_ACCESS_KEY,
        aws_secret_access_key=settings.S3_SECRET_KEY,
        region_name=settings.S3_REGION,
    )


async def show() -> None:
    async with _session().client("s3", endpoint_url=settings.S3_ENDPOINT) as c:
        try:
            res = await c.get_bucket_cors(Bucket=settings.S3_BUCKET)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("NoSuchCORSConfiguration", "404"):
                print(f"Бакет {settings.S3_BUCKET}: CORS не настроен")
                return
            raise
        print(f"Бакет {settings.S3_BUCKET}, текущие правила CORS:")
        for rule in res.get("CORSRules", []):
            print(f"  origins={rule.get('AllowedOrigins')} "
                  f"methods={rule.get('AllowedMethods')} "
                  f"headers={rule.get('AllowedHeaders')} "
                  f"expose={rule.get('ExposeHeaders')} "
                  f"max_age={rule.get('MaxAgeSeconds')}")


async def apply(origins: list[str]) -> None:
    rules = [
        # Заливка исходника: presigned POST из админки.
        {
            "AllowedOrigins": origins,
            "AllowedMethods": ["POST"],
            "AllowedHeaders": ["*"],
            "ExposeHeaders": ["ETag"],
            "MaxAgeSeconds": 3600,
        },
        # Воспроизведение: hls.js читает master/варианты/сегменты через XHR.
        # HEAD нужен плееру для проверки диапазонов, GET — собственно данные.
        {
            "AllowedOrigins": origins,
            "AllowedMethods": ["GET", "HEAD"],
            "AllowedHeaders": ["*"],
            "ExposeHeaders": ["Content-Length", "Content-Range", "ETag"],
            "MaxAgeSeconds": 86400,
        },
    ]
    async with _session().client("s3", endpoint_url=settings.S3_ENDPOINT) as c:
        await c.put_bucket_cors(
            Bucket=settings.S3_BUCKET,
            CORSConfiguration={"CORSRules": rules},
        )
    print(f"CORS записан на бакет {settings.S3_BUCKET} для origins: {', '.join(origins)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Настройка CORS бакета для видео-постов")
    parser.add_argument("--apply", action="store_true", help="записать правила (иначе только показать)")
    parser.add_argument(
        "--origin", action="append", dest="origins",
        help="разрешённый origin, можно повторять (по умолчанию localhost-дев)",
    )
    args = parser.parse_args()

    if args.apply:
        asyncio.run(apply(args.origins or DEFAULT_ORIGINS))
    else:
        asyncio.run(show())


if __name__ == "__main__":
    main()
