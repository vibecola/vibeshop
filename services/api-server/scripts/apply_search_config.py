#!/usr/bin/env python3
"""
Заливает настройки поиска из app/typesense/search_config.py через админ-API:
синонимы products/catalog, стоп-слова и пресет mobile_search_products.

Идёт через API, а не в Typesense напрямую: источник правды для синонимов,
стоп-слов и пресетов — Postgres, и `POST .../resync` стёр бы всё, чего нет
в БД. Курации в БД не хранятся — их пишет `python -m app.typesense.setup_collections`.

X-Service-Token принимается только в обход прокси — запускать внутри контейнера
api-server (токен берётся из SERVICE_TOKEN или файла SERVICE_TOKEN_FILE):

    docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
        exec api-server python scripts/apply_search_config.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.typesense.search_config import (  # noqa: E402
    SEARCH_PRODUCTS_PRESET,
    SEARCH_STOPWORDS,
    SYNONYMS,
)

_STOPWORD_SET = "ru_search_stopwords"
_PRESET = "mobile_search_products"


def _requests() -> list[tuple[str, dict]]:
    requests = [
        (f"/admin/typesense/synonyms/{collection}/{name}", {"value": value})
        for collection, items in SYNONYMS.items()
        for name, value in items.items()
    ]
    requests.append(
        (f"/admin/typesense/stopwords/{_STOPWORD_SET}", {"stopwords": SEARCH_STOPWORDS, "locale": "ru"})
    )
    requests.append((f"/admin/typesense/presets/{_PRESET}", {"value": SEARCH_PRODUCTS_PRESET}))
    return requests


def _put(api: str, token: str, path: str, body: dict) -> tuple[int, str]:
    request = urllib.request.Request(
        api.rstrip("/") + path,
        data=json.dumps(body, ensure_ascii=False).encode(),
        method="PUT",
        headers={"Content-Type": "application/json", "X-Service-Token": token},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default="http://127.0.0.1:8000/api")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    requests = _requests()
    if args.dry_run:
        for path, body in requests:
            print(f"PUT {path} {json.dumps(body, ensure_ascii=False)}")
        return 0

    token = os.environ.get("SERVICE_TOKEN")
    token_file = os.environ.get("SERVICE_TOKEN_FILE")
    if not token and token_file and Path(token_file).is_file():
        token = Path(token_file).read_text(encoding="utf-8").strip()
    if not token:
        print("Нет ни SERVICE_TOKEN, ни читаемого SERVICE_TOKEN_FILE", file=sys.stderr)
        return 2

    failed = 0
    for path, body in requests:
        status, text = _put(args.api, token, path, body)
        ok = 200 <= status < 300
        failed += not ok
        print(f"{'OK ' if ok else 'ERR'} {status} PUT {path}" + ("" if ok else f" — {text[:300]}"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
