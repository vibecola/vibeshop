"""Пересчёт слоя фильтров (NEC-634).

    python -m scripts.filter_layer_recompute --company 78          # отчёт, ничего не пишет
    python -m scripts.filter_layer_recompute --all --apply          # записать всё

Пишутся только товары с изменившимся набором строк; очередь неразобранного
компании перезаполняется. На проде — внутри контейнера:
`docker exec api-server python -m scripts.filter_layer_recompute --all`.
"""
from __future__ import annotations

import argparse
import asyncio

from app.database import connect_db
from app.services.filter_layer.recompute import FilterLayerService, RecomputeResult


def _print(r: RecomputeResult) -> None:
    queue = ", ".join(f"{k} {v}" for k, v in sorted(r.queue.items())) or "—"
    print(f"компания {r.company_id}: товаров {r.products}, строк {r.rows}, изменилось {r.changed}; очередь: {queue}")


async def run(company: int | None, apply: bool) -> None:
    pool = await connect_db()
    try:
        service = FilterLayerService(pool)
        if company is not None:
            _print(await service.recompute_company(company, apply=apply))
        else:
            for r in await service.recompute_all(apply=apply):
                _print(r)
    finally:
        await pool.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--company", type=int)
    group.add_argument("--all", action="store_true")
    parser.add_argument("--apply", action="store_true", help="записать (без флага — только отчёт)")
    args = parser.parse_args(argv)
    asyncio.run(run(args.company, args.apply))


if __name__ == "__main__":
    main()
