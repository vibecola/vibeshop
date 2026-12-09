"""Незнакомый формат называется незнакомым, а не «у вас нет <shop>» (NEC-549).

Любая ссылка, кроме Tilda и Google Drive, объявляется YML-фидом
(`detect_importer_slug`) — иначе её пришлось бы отклонять на создании, не
заглянув внутрь. Поэтому выгрузка Битрикса доезжала до YML-парсера и падала с
«В YML отсутствует элемент <shop>»: формально верно, а читается как «вы
прислали сломанный YML», хотя YML компания и не обещала.
"""

from pathlib import Path

import pytest

from catalog_importer.importers.xlsx.product_row import (
    FormatNotRecognized,
    ImportValidationError,
)
from catalog_importer.importers.yml import parse_yml


def _xml(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "feed.xml"
    path.write_text(body, encoding="utf-8")
    return path


def test_foreign_xml_is_an_unrecognized_format(tmp_path: Path) -> None:
    path = _xml(tmp_path, "<catalog><product><name>Стул</name></product></catalog>")

    with pytest.raises(FormatNotRecognized) as exc_info:
        parse_yml(path)

    assert exc_info.value.code == "format_unknown"


def test_the_message_names_what_we_saw_and_does_not_blame_the_company(
    tmp_path: Path,
) -> None:
    path = _xml(tmp_path, "<catalog><product/></catalog>")

    with pytest.raises(FormatNotRecognized) as exc_info:
        parse_yml(path)

    message = str(exc_info.value)
    assert "catalog" in message  # что мы увидели на самом деле
    assert "<shop>" not in message  # претензия к чужому формату — не претензия


def test_a_yml_missing_shop_is_still_a_broken_yml(tmp_path: Path) -> None:
    """Корень назвался yml_catalog: формат мы узнали, а вот файл действительно бит."""
    path = _xml(tmp_path, "<yml_catalog><offers/></yml_catalog>")

    with pytest.raises(ImportValidationError) as exc_info:
        parse_yml(path)

    assert not isinstance(exc_info.value, FormatNotRecognized)
    assert "<shop>" in str(exc_info.value)


def test_unrecognized_format_is_still_an_import_validation_error(tmp_path: Path) -> None:
    """Иначе воркер, ловящий ImportValidationError, пропустил бы новый случай."""
    path = _xml(tmp_path, "<catalog/>")

    with pytest.raises(ImportValidationError):
        parse_yml(path)
