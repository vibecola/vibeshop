from catalog_importer.importers.common.html import html_to_text


def test_html_to_text_unescapes_and_renders_breaks():
    assert html_to_text("a&lt;br /&gt;b") == "a\nb"


def test_html_to_text_renders_plain_break():
    assert html_to_text("a<br/>b") == "a\nb"


def test_html_to_text_lists():
    assert html_to_text("<ul><li>x</li><li>y</li></ul>") == "- x\n- y"


def test_html_to_text_paragraphs():
    assert html_to_text("<p>Первый</p><p>Второй</p>") == "Первый\n\nВторой"


def test_html_to_text_collapses_whitespace():
    assert html_to_text("  a   b  ") == "a b"
