"""
Преобразование HTML-описаний в структурированные блоки для Flutter.

Поддерживаемые теги: <p>, <br>, <ul>, <ol>, <li>.
Остальные теги вырезаются, но их текстовое содержимое сохраняется.
"""

import re
from html.parser import HTMLParser
from typing import Literal

type BlockType = Literal["paragraph", "bullet", "ordered"]


class DescriptionBlock:
    __slots__ = ("type", "text", "index")

    def __init__(self, type: BlockType, text: str, index: int | None = None) -> None:
        self.type = type
        self.text = text
        self.index = index  # только для ordered

    def to_dict(self) -> dict:
        d: dict = {"type": self.type, "text": self.text}
        if self.index is not None:
            d["index"] = self.index
        return d


class _HtmlToBlocks(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._blocks: list[DescriptionBlock] = []

        # Текущий буфер текста
        self._buf: list[str] = []

        # Контекст списка
        self._in_ul = False
        self._in_ol = False
        self._in_li = False
        self._ol_index = 0

        # Теги, чей контент полностью игнорируем (вместе с текстом внутри)
        self._skip_depth = 0
        self._SKIP_WITH_CONTENT = frozenset({"script", "style", "iframe"})

    # ------------------------------------------------------------------
    def handle_starttag(self, tag: str, attrs: list) -> None:
        tag = tag.lower()

        if self._skip_depth > 0:
            if tag in self._SKIP_WITH_CONTENT:
                self._skip_depth += 1
            return

        if tag in self._SKIP_WITH_CONTENT:
            self._skip_depth += 1
            return

        if tag == "ul":
            self._flush_paragraph()
            self._in_ul = True
        elif tag == "ol":
            self._flush_paragraph()
            self._in_ol = True
            self._ol_index = 0
        elif tag == "li":
            self._flush_li()
            self._in_li = True
        elif tag in ("p", "div", "br"):
            self._flush_paragraph()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()

        if self._skip_depth > 0:
            if tag in self._SKIP_WITH_CONTENT:
                self._skip_depth -= 1
            return

        if tag == "ul":
            self._flush_li()
            self._in_ul = False
        elif tag == "ol":
            self._flush_li()
            self._in_ol = False
        elif tag == "li":
            self._flush_li()
        elif tag in ("p", "div"):
            self._flush_paragraph()

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        self._buf.append(data)

    # ------------------------------------------------------------------
    def _current_text(self) -> str:
        text = "".join(self._buf)
        text = re.sub(r"[ \t]+", " ", text).strip()
        # Убираем кавычки-обёртки «...»
        text = text.strip("\u00ab\u00bb")
        self._buf.clear()
        return text

    def _flush_paragraph(self) -> None:
        if self._in_li:
            return
        text = self._current_text()
        if text:
            self._blocks.append(DescriptionBlock("paragraph", text))

    def _flush_li(self) -> None:
        if not self._in_li:
            return
        text = self._current_text()
        if text:
            if self._in_ol:
                self._ol_index += 1
                self._blocks.append(DescriptionBlock("ordered", text, self._ol_index))
            else:
                self._blocks.append(DescriptionBlock("bullet", text))
        self._in_li = False

    # ------------------------------------------------------------------
    def get_blocks(self) -> list[DescriptionBlock]:
        # Сбрасываем остаток буфера как параграф
        text = self._current_text()
        if text:
            self._blocks.append(DescriptionBlock("paragraph", text))
        return self._blocks


def parse_description(html: str | None) -> list[dict]:
    """
    Принимает HTML-описание из БД, возвращает список блоков для Flutter.

    Пример вывода:
        [
          {"type": "paragraph", "text": "Текст..."},
          {"type": "bullet",    "text": "Пункт"},
          {"type": "ordered",   "text": "Первый пункт", "index": 1},
        ]
    """
    if not html:
        return []

    parser = _HtmlToBlocks()
    parser.feed(html)
    return [b.to_dict() for b in parser.get_blocks()]
