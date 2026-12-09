from __future__ import annotations

import html
from html.parser import HTMLParser


class _HtmlTextExtractor(HTMLParser):
    _BLOCK_TAGS = {
        "address",
        "article",
        "aside",
        "blockquote",
        "div",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "p",
        "section",
        "table",
        "tr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._blocks: list[tuple[str, str]] = []
        self._current: list[str] = []
        self._in_list_item = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._BLOCK_TAGS:
            self._finish_current("block")
        elif tag == "br":
            self._current.append("\n")
        elif tag == "li":
            self._finish_current("block")
            self._in_list_item = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "li":
            self._finish_current("list_item")
            self._in_list_item = False
        elif tag in self._BLOCK_TAGS:
            self._finish_current("block")

    def handle_data(self, data: str) -> None:
        self._current.append(data)

    def text(self) -> str:
        self._finish_current("list_item" if self._in_list_item else "block")
        rendered: list[str] = []
        previous_kind: str | None = None
        for kind, value in self._blocks:
            separator = "\n" if kind == previous_kind == "list_item" else "\n\n"
            if rendered:
                rendered.append(separator)
            rendered.append(f"- {value}" if kind == "list_item" else value)
            previous_kind = kind
        return "".join(rendered).strip()

    def _finish_current(self, kind: str) -> None:
        value = _normalize_text_block("".join(self._current))
        self._current = []
        if value:
            self._blocks.append((kind, value))


def html_to_text(value: str) -> str:
    """Преобразует HTML-разметку в простой текст.

    Снимает экранирование (в т.ч. двойное `&lt;br /&gt;`), переводит `<br>` в
    перевод строки, `<li>` в маркер `- `, блочные теги — в пустую строку-разделитель.
    """
    parser = _HtmlTextExtractor()
    parser.feed(html.unescape(value))
    parser.close()
    text = parser.text()
    return text or _normalize_text_block(html.unescape(value))


def _normalize_text_block(value: str) -> str:
    lines = []
    for line in value.replace("\xa0", " ").splitlines():
        normalized = " ".join(line.split())
        if normalized:
            lines.append(normalized)
    return "\n".join(lines)
