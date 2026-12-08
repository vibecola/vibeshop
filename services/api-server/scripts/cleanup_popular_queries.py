#!/usr/bin/env python3
"""
Приводит накопленные popular_queries к тому виду, в котором их теперь пишет
/search/log (normalize_popular_query).

До 2026-09-29 сервер записывал не запрос, а слова из подсветки первого
найденного товара: «Стул стулья», «Детскую,», «Кварц-<mark>винил</mark> spc)».
Скрипт нормализует каждую запись, склеивает совпавшие (счётчики
складываются), выбрасывает то, что в подсказку не годится, и удаляет старые
документы. Повторный запуск ничего не меняет.

    docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
        exec api-server python scripts/cleanup_popular_queries.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.search import normalize_popular_query, popular_query_doc_id  # noqa: E402

_COLLECTION = "popular_queries"


def plan(docs: list[dict]) -> tuple[list[dict], list[str]]:
    """Возвращает (документы на запись, id на удаление).

    Документ, который уже совпадает с итоговым, не переписывается.
    """
    merged: dict[str, dict] = {}
    for doc in docs:
        q = normalize_popular_query(str(doc.get("q", "")))
        if q is None:
            continue
        doc_id = popular_query_doc_id(q)
        target = merged.setdefault(
            doc_id, {"id": doc_id, "q": q, "count": 0, "is_public": True}
        )
        target["count"] += int(doc.get("count") or 0)

    current = {doc["id"]: doc for doc in docs}
    upserts = [
        doc
        for doc_id, doc in merged.items()
        if not (
            doc_id in current
            and current[doc_id].get("q") == doc["q"]
            and current[doc_id].get("count") == doc["count"]
        )
    ]
    stale = [doc_id for doc_id in current if doc_id not in merged]
    return upserts, stale


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    from app.typesense.client import get_typesense_admin_client

    documents = get_typesense_admin_client().collections[_COLLECTION].documents
    docs = [json.loads(line) for line in documents.export().splitlines() if line.strip()]
    upserts, stale = plan(docs)

    print(f"документов: {len(docs)}, записать: {len(upserts)}, удалить: {len(stale)}")
    for doc in sorted(upserts, key=lambda d: -d["count"])[:25]:
        print(f"  {doc['count']:5}  {doc['q']}")
    if args.dry_run:
        return 0

    if upserts:
        results = documents.import_(upserts, {"action": "upsert"})
        failed = [r for r in results if not r.get("success")]
        if failed:
            print(f"ошибки записи: {failed[:5]}", file=sys.stderr)
            return 1
    for doc_id in stale:
        documents[doc_id].delete()
    print("готово")
    return 0


if __name__ == "__main__":
    sys.exit(main())
