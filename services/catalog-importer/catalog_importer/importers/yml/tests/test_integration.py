from pathlib import Path

from catalog_importer.importers.registry import get_import_parser

_FIXTURES = Path(__file__).parent / "fixtures"


def test_registry_parses_full_fixture():
    parser = get_import_parser("yml")
    rows, errors = parser.parse_file(_FIXTURES / "sample.yml")

    # валидных offer ровно 2, один битый — в errors
    assert len(rows) == 2
    assert len(errors) == 1
    assert {r.sku for r in rows} == {"00-0220-6040", "200"}
