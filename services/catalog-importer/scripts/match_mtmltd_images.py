from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


def main() -> int:
    from catalog_importer.importers.mtmltd import read_product_collection_ids
    from catalog_importer.importers.mtmltd.image_matching import match_images

    if len(sys.argv) < 3:
        print("Usage: match_mtmltd_images.py <feed.txt> <images_root> [output.json]")
        return 1

    feed_path = Path(sys.argv[1])
    images_root = Path(sys.argv[2])
    output_path = Path(sys.argv[3]) if len(sys.argv) > 3 else None

    product_collection_ids = read_product_collection_ids(feed_path)
    result = match_images(images_root, product_collection_ids)

    payload = {
        "feed": str(feed_path),
        "images_root": str(images_root),
        "matched_count": len(result.matched),
        "matched": result.matched,
        "missing_collection_folder": list(result.missing_collection_folder),
        "missing_main_photo": list(result.missing_main_photo),
        "no_images_found": list(result.no_images_found),
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if output_path is not None:
        output_path.write_text(text, encoding="utf-8")
        print(f"Written to {output_path}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
