"""Записывает урезанную OpenAPI-спеку мобильного контура в файл.

Второй способ доставки того же артефакта, что отдаёт ручка
`/ghyenfgfk/openapi-mobile.json`: нужен, когда у получателя нет доступа к VPN
или его инструмент не ходит по сети. Фильтрация одна на оба пути —
`app.openapi_mobile.build_mobile_openapi`, чтобы файл и ручка не разошлись.

    uv run python -m scripts.dump_openapi [-o docs/api/openapi-mobile.json]

Запускается без БД, Redis и прочих зависимостей: спека собирается из объектов
роутеров, lifespan при этом не стартует.
"""

import argparse
import json
import sys
from pathlib import Path

from app.main import app
from app.openapi_mobile import build_mobile_openapi

_DEFAULT_OUT = Path("docs/api/openapi-mobile.json")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=_DEFAULT_OUT,
        help=f"куда записать (по умолчанию {_DEFAULT_OUT})",
    )
    args = parser.parse_args()

    spec = build_mobile_openapi(app)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    operations = sum(
        len([m for m in item if m in ("get", "post", "put", "patch", "delete")])
        for item in spec["paths"].values()
    )
    print(
        f"{args.out}: {len(spec['paths'])} путей, {operations} операций, "
        f"{len(spec['components']['schemas'])} схем, "
        f"{args.out.stat().st_size // 1024} КБ"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
