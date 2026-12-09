"""Что лежит по ссылке — по содержимому, а не по домену (NEC-545).

`feed_url.detect_importer_slug` отвечает на другой вопрос: «каким парсером
пробовать». Он смотрит на домен, и всё, кроме Tilda и Google Диска, объявляет
YML — иначе ссылку пришлось бы отклонять на создании, не заглянув внутрь.
Ошибается он поэтому регулярно, и узнаётся это через час, словами «В YML
отсутствует элемент <shop>»: формально верно, а читается как «вы прислали
сломанный YML», хотя YML компания не обещала.

Здесь заглядываем внутрь. Ответов пять, и они не сводятся к «да/нет»:

* **узнали и читаем** (`slug` есть) — можно считать товары прямо сейчас;
* **узнали и не читаем** (`slug is None`) — выгрузка 1С по ссылке: формат
  назвать можем, парсера под него нет, и делать вид, что это «неизвестный
  формат», значит потерять единственное, что мы про него знаем;
* **это страница сайта** — самая частая ошибка: вставили адрес магазина, а не
  выгрузки. Чинится другой ссылкой, а не разговором с поставщиком;
* **незнакомый формат** (`None`) — честный ответ и повод для заявки;
* **пусто** — тоже `None`.

Модуль ничего не скачивает и не разбирает: на входе первые байты, на выходе
имя формата. Так его можно позвать и на пробе, и на уже скачанном файле.
"""

from __future__ import annotations

import codecs
import re
from dataclasses import dataclass

# Сколько символов образца показываем человеку. Роль у него ровно одна: увидеть
# глазами, что мы получили не то, что он ожидал. Для этого хватает начала.
HEAD_CHARS = 400


@dataclass(frozen=True, slots=True)
class FeedFormat:
    """Формат, узнанный по содержимому.

    `slug` — парсер реестра, если он есть. `None` означает «формат назвали, а
    читать пока не умеем», и это не то же самое, что незнакомый формат.
    """

    key: str
    label: str
    slug: str | None


# Корни YML — ровно те, что принимает `importers/yml/parser.py`. Второй список
# рядом с первым разошёлся бы: проба обещала бы прочитать то, что парсер потом
# отвергнет.
_YML_ROOTS = frozenset({"yml_catalog", "shop"})

YML = FeedFormat("yml", "YML — выгрузка для Яндекс.Маркета", "yml")
COMMERCEML = FeedFormat("commerceml", "CommerceML — выгрузка 1С", None)
TILDA = FeedFormat("tilda", "каталог Tilda", "tilda")
TRANSISTOR = FeedFormat("transistor", "выгрузка Transistor (Arlight)", "transistor")
HTML = FeedFormat("html", "страница сайта", None)

# Корень выгрузки 1С. Латинское написание встречается у выгрузок, собранных не
# самой 1С, а сторонним модулем, и означает ровно то же самое.
_COMMERCEML_ROOTS = frozenset({"коммерческаяинформация", "commerceml"})

# Корень выгрузки Transistor. Одного корня мало: `data` носит кто угодно, а
# справочники самой этой выгрузки носят его же — поэтому в начале файла должен
# найтись ещё и товар. Ошибиться тут дороже, чем промолчать: назвав чужой XML
# нашим форматом, проба отправит человека заводить источник, который потом не
# прочитается.
_TRANSISTOR_ROOT = "data"
_TRANSISTOR_MARKER = re.compile(r"<\s*product[\s>]")

_XML_DECL = re.compile(rb"""<\?xml[^>]*encoding\s*=\s*["']([\w\-]+)["']""", re.I)
# Первый настоящий тег: пролог, комментарии и doctype пропускаем.
_FIRST_TAG = re.compile(r"<\s*([A-Za-z_À-￿][\w.\-:À-￿]*)")
_SKIPPED = re.compile(r"<\?.*?\?>|<!--.*?-->|<!\[CDATA\[.*?\]\]>|<!DOCTYPE[^>]*>", re.S | re.I)


def sniff_feed_format(head: bytes) -> FeedFormat | None:
    """Формат по первым байтам ответа. `None` — не узнали.

    Порядок проверок не косметика. Страница магазина проверяется первой:
    в её разметке слово `yml_catalog` встречается запросто (ссылка на выгрузку
    в футере), и подстрочный поиск объявил бы её фидом.
    """
    text = decode_head(head)
    stripped = text.lstrip("﻿ \t\r\n")
    if not stripped:
        return None

    lowered = stripped[:200].lower()
    if lowered.startswith("<!doctype html") or lowered.startswith("<html"):
        return HTML

    if stripped.startswith("{") and '"products"' in text:
        return TILDA

    root = _root_tag(stripped)
    if root is None:
        return None
    if root.lower() in _COMMERCEML_ROOTS:
        return COMMERCEML
    if root in _YML_ROOTS:
        return YML
    if root == _TRANSISTOR_ROOT and _TRANSISTOR_MARKER.search(stripped):
        return TRANSISTOR
    return None


def head_text(head: bytes) -> str:
    """Начало ответа для показа человеку.

    Без образца разговор о незнакомом формате невозможен: «мы такой не знаем»
    без единой строки файла компания проверить не может ничем.
    """
    return decode_head(head)[:HEAD_CHARS].strip()


def decode_head(head: bytes) -> str:
    """Байты в текст, не превращая кириллицу в мусор.

    Три источника правды по очереди: объявление XML, BOM, попытка utf-8.
    Последняя учитывает, что срез оборван по границе байта, а не символа:
    два-три байта хвоста могут быть началом целого символа, и без этого допуска
    честная utf-8-выгрузка объявлялась бы cp1251 и приезжала на экран мусором.
    cp1251 — не догадка, а последний рубеж: выгрузки 1С в нём приходят до сих
    пор, а декодируется им любая последовательность байт.
    """
    declared = _XML_DECL.search(head[:200])
    if declared:
        try:
            return head.decode(declared.group(1).decode("ascii"), errors="replace")
        except LookupError:
            pass

    if head.startswith(codecs.BOM_UTF8):
        return head.decode("utf-8-sig", errors="replace")

    for cut in range(0, 4):
        chunk = head[: len(head) - cut] if cut else head
        try:
            return chunk.decode("utf-8")
        except UnicodeDecodeError:
            continue
    return head.decode("cp1251", errors="replace")


def _root_tag(text: str) -> str | None:
    """Имя корневого элемента, без разбора всего документа.

    Полноценный парсер здесь не годится: на входе первые байты, документ
    заведомо оборван, и `ElementTree` на нём падает раньше, чем доберётся до
    имени корня.
    """
    body = _SKIPPED.sub(" ", text)
    found = _FIRST_TAG.search(body)
    return found.group(1) if found else None
