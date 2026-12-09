from __future__ import annotations

import json
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


XLSX_PATH = Path("Шаблон импорта товаров v1.xlsx")


def _json_default(value: object) -> str:
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def main() -> int:
    from catalog_importer.importers.xlsx import ImportValidationError, parse_xlsx

    path = Path(sys.argv[1]) if len(sys.argv) > 1 else XLSX_PATH

    try:
        rows, errors = parse_xlsx(path)
    except ImportValidationError as exc:
        print(f"STRUCTURAL ERROR: {exc}")
        return 1

    payload = {
        "path": str(path),
        "rows_count": len(rows),
        "errors_count": len(errors),
        "rows": [asdict(row) for row in rows],
        "errors": errors,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
