from pathlib import Path

import pytest

from catalog_importer.importers.registry import (
    ImportParser,
    UnknownImporterError,
    get_import_parser,
)
from catalog_importer.importers.xlsx import ImportValidationError, ProductRow


def test_get_import_parser_returns_builtin_xlsx() -> None:
    parser = get_import_parser("xlsx")

    assert parser.slug == "xlsx"
    assert ".xlsx" in parser.accepted_extensions


def test_get_import_parser_returns_lighttech() -> None:
    parser = get_import_parser("lighttech")

    assert parser.slug == "lighttech"
    assert ".xlsx" in parser.accepted_extensions


def test_get_import_parser_returns_mtmltd() -> None:
    parser = get_import_parser("mtmltd")

    assert parser.slug == "mtmltd"
    assert ".txt" in parser.accepted_extensions


def test_get_import_parser_returns_yml() -> None:
    parser = get_import_parser("yml")

    assert parser.slug == "yml"
    assert ".yml" in parser.accepted_extensions
    assert ".xml" in parser.accepted_extensions


def test_get_import_parser_returns_apphome_commerceml() -> None:
    parser = get_import_parser("apphome_commerceml")

    assert parser.slug == "apphome_commerceml"
    assert parser.accepted_extensions == (".json",)


def test_parse_file_rejects_xlsx_for_yml(tmp_path: Path) -> None:
    parser = get_import_parser("yml")
    with pytest.raises(ImportValidationError):
        parser.parse_file(tmp_path / "x.xlsx")


def test_get_import_parser_rejects_unknown_slug() -> None:
    with pytest.raises(UnknownImporterError, match="unknown importer"):
        get_import_parser("company-missing")


def test_parser_checks_extension_before_parse(tmp_path: Path) -> None:
    called = False

    def parse(path: str | Path) -> tuple[list[ProductRow], list[str]]:
        nonlocal called
        called = True
        return [], []

    parser = ImportParser(
        slug="txt-only",
        accepted_extensions=(".txt",),
        parse=parse,
    )

    with pytest.raises(ImportValidationError, match="accepts .txt"):
        parser.parse_file(tmp_path / "catalog.json")

    assert called is False


def test_parser_calls_parse_for_supported_extension(tmp_path: Path) -> None:
    seen = []

    def parse(path: str | Path) -> tuple[list[ProductRow], list[str]]:
        seen.append(Path(path).name)
        return [], ["row 2: bad"]

    parser = ImportParser(
        slug="txt-only",
        accepted_extensions=(".txt",),
        parse=parse,
    )

    rows, errors = parser.parse_file(tmp_path / "catalog.txt")

    assert rows == []
    assert errors == ["row 2: bad"]
    assert seen == ["catalog.txt"]


# ── Что можно прислать файлом, а что только ссылкой (NEC-544) ──────────────
#
# `accepted_extensions` отвечает на вопрос «что этот парсер умеет читать».
# Загрузка файлом спрашивает другое: «что из этого мы принимаем через форму».
# Разница не косметическая: .json от Tilda парсер прочтёт, но фид на то и фид,
# что приезжает по ссылке сам, и одноразовый файл устареет к вечеру.


def test_official_template_is_uploaded_as_xlsx() -> None:
    assert get_import_parser("xlsx").upload_extensions == (".xlsx",)


def test_text_price_is_uploaded_as_txt() -> None:
    assert get_import_parser("mtmltd").upload_extensions == (".txt",)


def test_a_feed_format_has_nothing_to_upload() -> None:
    assert get_import_parser("tilda").upload_extensions == ()
    assert get_import_parser("apphome_commerceml").upload_extensions == ()


def test_yml_arrives_by_link_too() -> None:
    assert get_import_parser("yml").upload_extensions == ()


def test_get_import_parser_returns_transistor() -> None:
    parser = get_import_parser("transistor")

    assert parser.slug == "transistor"
    assert parser.accepted_extensions == (".xml",)


def test_transistor_arrives_by_link_only() -> None:
    # выгрузка приезжает пятью файлами (товары + четыре справочника) из-под
    # авторизации — формой такое не грузят
    assert get_import_parser("transistor").upload_extensions == ()


# ── Формат из нескольких файлов (Transistor) ──────────────────────────────
#
# Выгрузка Transistor приезжает пятью файлами: товары и четыре справочника с
# фиксированными именами в той же папке. Состав объявляет сам формат, а не
# настройки источника: он одинаков у всех, кто пришлёт эту выгрузку, тогда как
# `feed_sources.rules` — про соглашения конкретного магазина.


def test_transistor_declares_the_files_it_needs_next_to_the_feed() -> None:
    assert get_import_parser("transistor").companion_files == (
        "groups.xml",
        "brands.xml",
        "series.xml",
        "units.xml",
        "statuses.xml",
    )


def test_a_single_file_format_declares_no_companions() -> None:
    assert get_import_parser("yml").companion_files == ()
    assert get_import_parser("tilda").companion_files == ()
