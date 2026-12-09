"""Формат узнаётся по содержимому, а не по домену (NEC-545).

`feed_url.detect_importer_slug` объявляет YML всё, что не Tilda и не Google
Drive: иначе ссылку пришлось бы отклонять на создании, не заглянув внутрь.
Цена этого — выгрузка Битрикса доезжает до YML-парсера и падает через час
словами «В YML отсутствует элемент <shop>», которые компания читает как свою
вину.

Проба заглядывает внутрь ДО создания источника, и здесь у неё пять ответов, а
не два: узнали и читаем, узнали и не читаем, это вообще страница сайта,
незнакомый формат, пусто.
"""

from catalog_importer.services import feed_sniff


def test_yml_is_recognized_and_has_a_parser() -> None:
    head = b'<?xml version="1.0" encoding="UTF-8"?>\n<yml_catalog date="2026-01-01">'

    found = feed_sniff.sniff_feed_format(head)

    assert found is not None
    assert found.key == "yml"
    assert found.slug == "yml"


def test_a_bare_shop_root_is_yml_too() -> None:
    """Второй корень YML — его же принимает и парсер (`_YML_ROOTS`)."""
    found = feed_sniff.sniff_feed_format(b"<shop><offers/></shop>")

    assert found is not None
    assert found.slug == "yml"


def test_commerceml_in_windows_1251_is_recognized() -> None:
    """Выгрузка 1С приезжает в cp1251, и в utf-8 её корень не читается вовсе."""
    body = (
        '<?xml version="1.0" encoding="windows-1251"?>'
        "<КоммерческаяИнформация ВерсияСхемы=\"2.05\">"
    ).encode("cp1251")

    found = feed_sniff.sniff_feed_format(body)

    assert found is not None
    assert found.key == "commerceml"


def test_commerceml_is_recognized_but_not_readable() -> None:
    """Узнать формат и уметь его читать — разные вещи, и врать нельзя ни в одну.

    Единственный парсер CommerceML в реестре берёт снимок папки Google Диска, а
    не одиночный XML по ссылке. Значит честный ответ — «это выгрузка 1С, но
    по ссылке мы её пока не читаем», а не «неизвестный формат».
    """
    found = feed_sniff.sniff_feed_format(
        '<КоммерческаяИнформация/>'.encode()
    )

    assert found is not None
    assert found.slug is None
    assert "1С" in found.label


def test_tilda_json_is_recognized() -> None:
    head = b'{"products":[{"uid":"1","title":"\xd0\xa1\xd1\x82\xd1\x83\xd0\xbb"}],"parts":[]}'

    found = feed_sniff.sniff_feed_format(head)

    assert found is not None
    assert found.key == "tilda"
    assert found.slug == "tilda"


def test_a_site_page_is_not_an_unknown_format() -> None:
    """Самая частая ошибка: вставили адрес магазина, а не выгрузки.

    Ответ «незнакомый формат» отправил бы компанию искать вину у поставщика,
    хотя чинится это одной другой ссылкой.
    """
    head = b"<!DOCTYPE html>\n<html lang=\"ru\"><head><title>\xd0\x9c\xd0\xb0\xd0\xb3</title>"

    found = feed_sniff.sniff_feed_format(head)

    assert found is not None
    assert found.key == "html"
    assert found.slug is None


def test_html_wins_over_an_xml_looking_body() -> None:
    """У страницы магазина в разметке легко встречается слово из фида."""
    head = b"<html><body>yml_catalog</body></html>"

    assert feed_sniff.sniff_feed_format(head).key == "html"


def test_a_foreign_xml_stays_unknown() -> None:
    """Выгрузка Битрикса своего корня нам не обещала — и это не её вина."""
    assert feed_sniff.sniff_feed_format(b"<catalog><product/></catalog>") is None


def test_an_empty_body_is_unknown() -> None:
    assert feed_sniff.sniff_feed_format(b"") is None


def test_head_text_shows_the_first_lines_to_a_human() -> None:
    """Незнакомый формат показывают глазами: без образца разговор невозможен."""
    body = "<catalog>\n  <product>Стул</product>\n</catalog>\n".encode()

    text = feed_sniff.head_text(body)

    assert "Стул" in text


def test_head_text_reads_windows_1251_too() -> None:
    body = "<Каталог>Стул</Каталог>".encode("cp1251")

    assert "Стул" in feed_sniff.head_text(body)


def test_head_text_is_bounded() -> None:
    """Это образец для экрана, а не файл: мегабайт в ответе никто не прочитает."""
    text = feed_sniff.head_text(b"x" * 100_000)

    assert len(text) <= feed_sniff.HEAD_CHARS


# ── Transistor: корень `data` слишком общий, чтобы верить одному ему ───────


def test_transistor_export_is_recognized() -> None:
    head = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<data version="3.00" created="2026-09-09T00:00:00+03:00">\n'
        b"  <product>\n    <article>018981</article>"
    )

    found = feed_sniff.sniff_feed_format(head)

    assert found is not None
    assert found.key == "transistor"
    assert found.slug == "transistor"


def test_a_bare_data_root_is_not_claimed_as_transistor() -> None:
    """`<data>` носит кто угодно, а вот `<data>` с товарами внутри — уже они.

    Ошибиться здесь дороже, чем промолчать: назвав чужой XML выгрузкой
    Transistor, проба отправила бы человека заводить источник, который потом
    не прочитается.
    """
    assert feed_sniff.sniff_feed_format(b"<data><rows><row/></rows></data>") is None


def test_a_dictionary_of_the_same_export_is_not_a_feed() -> None:
    """Справочники приезжают с тем же корнем `data`, но товаров в них нет.

    Ткнуть фидом в groups.xml — обычная ошибка, и ответ на неё должен вести к
    «тут нет товаров», а не к успешному созданию источника.
    """
    head = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n<data version="3.00">\n'
        b"  <groups>\n    <group><id>332</id>"
    )

    assert feed_sniff.sniff_feed_format(head) is None
