"""Проба ссылки: что внутри фида, ДО создания источника (NEC-545).

Сегодня узнать, что мы прочитаем по ссылке, можно единственным способом:
завести источник и дождаться прогона. Компания 41 так и не поняла, работает ли
общий фид, и завела девять источников по одному на категорию — каждый с
`delete_missing`, каждый удаляющий чужие товары. Проба существует ради этого
одного вопроса, заданного до записи в БД.

Ничего не пишет: ни источника, ни задачи, ни заявки. Скачанный файл удаляется
здесь же.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from catalog_importer.services import feed_probe
from catalog_importer.services.feed_fetcher import (
    FeedFetchFailed,
    FeedFetchRetriable,
    FetchResult,
)

YML = """<?xml version="1.0" encoding="UTF-8"?>
<yml_catalog><shop><offers>
  <offer id="1"><name>Стул</name><price>500</price><vendorCode>ST-1</vendorCode></offer>
  <offer id="2"><name>Стол</name><price>900</price><vendorCode>ST-2</vendorCode></offer>
  <offer id="3"><name>Диван</name><price></price><vendorCode>ST-3</vendorCode></offer>
</offers></shop></yml_catalog>"""

TILDA = json.dumps(
    {"products": [{"uid": "1", "sku": "A", "title": "Стул", "price": "5"}]}
)


def _serving(body: bytes | str):
    """Фетчер, который «скачал» ровно этот ответ."""
    raw = body.encode("utf-8") if isinstance(body, str) else body

    async def fetch(url, *, dest_path, max_mb, timeout_s, head_bytes=None, cookie=None):
        Path(dest_path).write_bytes(raw[:head_bytes] if head_bytes else raw)
        return FetchResult(path=Path(dest_path), sha256="x", content_type="")

    return fetch


def _failing(exc: Exception):
    async def fetch(url, *, dest_path, max_mb, timeout_s, head_bytes=None, cookie=None):
        raise exc

    return fetch


async def _probe(monkeypatch, tmp_path, body, *, slug="yml", fetch=None, format_only=False):
    monkeypatch.setattr(feed_probe, "fetch_feed", fetch or _serving(body))
    return await feed_probe.probe(
        "https://shop.example/feed.xml",
        slug=slug,
        dest_dir=tmp_path,
        max_mb=50,
        timeout_s=10,
        format_only=format_only,
    )


@pytest.mark.asyncio
async def test_a_readable_feed_answers_with_numbers(monkeypatch, tmp_path) -> None:
    answer = await _probe(monkeypatch, tmp_path, YML)

    assert answer["reason"] is None
    assert answer["importer_slug"] == "yml"
    assert answer["products"] == 2
    assert answer["with_price"] == 2
    assert answer["with_sku"] == 2


@pytest.mark.asyncio
async def test_rows_that_did_not_read_are_named_separately(monkeypatch, tmp_path) -> None:
    """Строка без цены YML отбрасывается целиком, и молчать про неё нельзя.

    «Нашли 2 товара» на фиде из трёх — это правда, из которой компания сделает
    неверный вывод. Третья строка не потерялась, она не прочиталась, и причина
    у неё есть.
    """
    answer = await _probe(monkeypatch, tmp_path, YML)

    assert answer["skipped"] == 1
    assert answer["without_price"] == 1


@pytest.mark.asyncio
async def test_samples_let_a_human_check_against_the_shop(monkeypatch, tmp_path) -> None:
    answer = await _probe(monkeypatch, tmp_path, YML)

    assert [item["name"] for item in answer["samples"]] == ["Стул", "Стол"]
    assert answer["samples"][0]["price"] == "500"


@pytest.mark.asyncio
async def test_a_price_reads_like_a_price(monkeypatch, tmp_path) -> None:
    """Decimal хранит масштаб выгрузки, и `str` возвращает его дословно.

    Живой каталог Tilda отдавал «7500.0000», и на экране рядом с рублями это
    читалось как что угодно, только не цена. Нули хвоста снимаем, значащие
    знаки оставляем: 0.001 кг сахара остаётся собой.
    """
    answer = await _probe(monkeypatch, tmp_path, YML)

    assert answer["samples"][0]["price"] == "500"


@pytest.mark.asyncio
async def test_a_site_page_is_told_apart_from_an_unknown_format(
    monkeypatch, tmp_path
) -> None:
    """Вставили адрес магазина вместо выгрузки — чинится другой ссылкой."""
    answer = await _probe(
        monkeypatch, tmp_path, "<!DOCTYPE html><html><body>Маг</body></html>"
    )

    assert answer["reason"] == feed_probe.NOT_A_FEED
    assert answer["format"] == "html"
    # Число товаров не посчитано, и ноль тут был бы неправдой: не «товаров нет»,
    # а «мы их не считали».
    assert answer["products"] is None


@pytest.mark.asyncio
async def test_an_unknown_format_comes_back_with_a_sample(monkeypatch, tmp_path) -> None:
    answer = await _probe(
        monkeypatch, tmp_path, "<catalog><product>Стул</product></catalog>"
    )

    assert answer["reason"] == feed_probe.FORMAT_UNKNOWN
    assert answer["format"] is None
    assert "Стул" in answer["head"]


@pytest.mark.asyncio
async def test_a_named_format_without_a_parser_is_not_unknown(
    monkeypatch, tmp_path
) -> None:
    """Выгрузку 1С мы узнаём, а по ссылке пока не читаем. Это разные новости."""
    body = '<?xml version="1.0" encoding="windows-1251"?><КоммерческаяИнформация/>'
    answer = await _probe(monkeypatch, tmp_path, body.encode("cp1251"))

    assert answer["reason"] == feed_probe.NO_PARSER
    assert answer["format"] == "commerceml"
    assert "1С" in answer["format_label"]


@pytest.mark.asyncio
async def test_a_recognized_but_broken_feed_says_so(monkeypatch, tmp_path) -> None:
    """Корень наш, а внутри пусто: формат мы узнали, файл действительно бит."""
    answer = await _probe(monkeypatch, tmp_path, "<yml_catalog><shop/></yml_catalog>")

    assert answer["reason"] == feed_probe.UNREADABLE
    assert answer["format"] == "yml"
    assert answer["message"]


@pytest.mark.asyncio
async def test_an_empty_catalog_is_its_own_answer(monkeypatch, tmp_path) -> None:
    """Ноль товаров — не ошибка формата, и предлагать разбор тут нечего."""
    answer = await _probe(
        monkeypatch, tmp_path, "<yml_catalog><shop><offers/></shop></yml_catalog>"
    )

    assert answer["reason"] == feed_probe.EMPTY
    assert answer["products"] == 0


@pytest.mark.asyncio
async def test_a_permanent_download_error_keeps_its_words(monkeypatch, tmp_path) -> None:
    answer = await _probe(
        monkeypatch, tmp_path, "", fetch=_failing(FeedFetchFailed("фид вернул 404"))
    )

    assert answer["reason"] == feed_probe.FETCH_FAILED
    assert "404" in answer["message"]


@pytest.mark.asyncio
async def test_a_temporary_download_error_is_a_different_answer(
    monkeypatch, tmp_path
) -> None:
    """«Сейчас не открылось» и «такой ссылки нет» ведут в разные стороны."""
    answer = await _probe(
        monkeypatch, tmp_path, "", fetch=_failing(FeedFetchRetriable("таймаут"))
    )

    assert answer["reason"] == feed_probe.FETCH_RETRY


@pytest.mark.asyncio
async def test_nothing_is_left_on_disk(monkeypatch, tmp_path) -> None:
    """Проба идёт по кнопке и без записи. Файл, оставшийся от неё, — мусор,
    который никто не уберёт: задачи-то нет."""
    await _probe(monkeypatch, tmp_path, YML)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_the_download_directory_is_created_if_missing(monkeypatch, tmp_path) -> None:
    """Каталог загрузок заводит воркер, а проба идёт в процессе API.

    На свежем контейнере первая же проба падала FileNotFoundError: качалка
    открывает файл на запись, а класть его некуда. Компания видела 500 и
    решала, что дело в её ссылке.
    """
    missing = tmp_path / "var" / "imports"

    monkeypatch.setattr(feed_probe, "fetch_feed", _serving(YML))
    answer = await feed_probe.probe(
        "https://shop.example/feed.xml",
        slug="yml",
        dest_dir=missing,
        max_mb=50,
        timeout_s=10,
    )

    assert answer["reason"] is None


@pytest.mark.asyncio
async def test_tilda_is_fetched_by_its_own_fetcher(monkeypatch, tmp_path) -> None:
    """Tilda отдаёт каталог срезами: обычная качалка привезёт первую страницу."""
    called = {}

    async def tilda(url, *, dest_path, max_mb, timeout_s):
        called["yes"] = True
        Path(dest_path).write_text(TILDA, encoding="utf-8")
        return FetchResult(path=Path(dest_path), sha256="x", content_type="")

    monkeypatch.setattr(feed_probe, "fetch_tilda_feed", tilda)
    monkeypatch.setattr(feed_probe, "fetch_feed", _serving(""))

    answer = await feed_probe.probe(
        "https://store.tildaapi.com/api/getproductslist?storepartuid=1&recid=2",
        slug="tilda",
        dest_dir=tmp_path,
        max_mb=50,
        timeout_s=10,
    )

    assert called == {"yes": True}
    assert answer["importer_slug"] == "tilda"


@pytest.mark.asyncio
async def test_a_company_fork_survives_the_sniffer(monkeypatch, tmp_path) -> None:
    """По содержимому форк не отличить: `sonandsova` — это тот же JSON Tilda.

    Взяв слаг из пробы буквально, проба считала бы каталог общими правилами и
    показала бы компании, у которой цена лежит в описании, ноль цен.
    """

    async def tilda(url, *, dest_path, max_mb, timeout_s):
        Path(dest_path).write_text(TILDA, encoding="utf-8")
        return FetchResult(path=Path(dest_path), sha256="x", content_type="")

    monkeypatch.setattr(feed_probe, "fetch_tilda_feed", tilda)

    answer = await feed_probe.probe(
        "https://store.tildaapi.com/api/getproductslist?storepartuid=1&recid=2",
        slug="sonandsova",
        dest_dir=tmp_path,
        max_mb=50,
        timeout_s=10,
    )

    assert answer["importer_slug"] == "sonandsova"


# --- Две ступени (NEC-545) --------------------------------------------------
#
# Полная проба качает фид целиком и разбирает его: до полуминуты, и всё это
# время на экране ничего. Первый вопрос при этом дешёвый и отвечается по первой
# строке: «что это вообще». Поэтому проба спрашивает дважды — сперва формат,
# потом товары, — и незнакомый формат до второго шага не доходит вовсе.


@pytest.mark.asyncio
async def test_the_first_step_names_the_format_without_counting(
    monkeypatch, tmp_path
) -> None:
    answer = await _probe(monkeypatch, tmp_path, YML, format_only=True)

    assert answer["stage"] == feed_probe.STAGE_FORMAT
    assert answer["reason"] is None
    assert answer["format"] == "yml"
    assert answer["importer_slug"] == "yml"
    # Товары на этом шаге не считали, и ноль тут был бы неправдой.
    assert answer["products"] is None


@pytest.mark.asyncio
async def test_the_first_step_reads_only_the_beginning(monkeypatch, tmp_path) -> None:
    """Иначе смысла в двух шагах нет: первый качал бы столько же, сколько второй."""
    asked = {}

    async def fetch(url, *, dest_path, max_mb, timeout_s, head_bytes=None, cookie=None):
        asked["head_bytes"] = head_bytes
        Path(dest_path).write_text(YML, encoding="utf-8")
        return FetchResult(path=Path(dest_path), sha256="x", content_type="")

    monkeypatch.setattr(feed_probe, "fetch_feed", fetch)
    await feed_probe.probe(
        "https://shop.example/feed.xml",
        slug="yml",
        dest_dir=tmp_path,
        max_mb=50,
        timeout_s=10,
        format_only=True,
    )

    assert asked["head_bytes"]


@pytest.mark.asyncio
async def test_an_unknown_format_never_reaches_the_second_step(
    monkeypatch, tmp_path
) -> None:
    """Разбирать его мы всё равно не станем, а фид бывает на полсотни мегабайт."""
    answer = await _probe(
        monkeypatch, tmp_path, "<catalog><product/></catalog>", format_only=True
    )

    assert answer["stage"] == feed_probe.STAGE_FORMAT
    assert answer["reason"] == feed_probe.FORMAT_UNKNOWN
    assert answer["head"]


@pytest.mark.asyncio
async def test_tilda_is_recognized_from_its_first_slice(monkeypatch, tmp_path) -> None:
    """Первый шаг ходит обычной качалкой даже к Tilda: срезы нужны для счёта,
    а для «что это» хватает первой страницы ответа."""

    async def slices(url, *, dest_path, max_mb, timeout_s):
        raise AssertionError("склейка срезов на первом шаге не нужна")

    async def fetch(url, *, dest_path, max_mb, timeout_s, head_bytes=None, cookie=None):
        Path(dest_path).write_text(TILDA, encoding="utf-8")
        return FetchResult(path=Path(dest_path), sha256="x", content_type="")

    monkeypatch.setattr(feed_probe, "fetch_tilda_feed", slices)
    monkeypatch.setattr(feed_probe, "fetch_feed", fetch)

    answer = await feed_probe.probe(
        "https://store.tildaapi.com/api/getproductslist?storepartuid=1&recid=2",
        slug="tilda",
        dest_dir=tmp_path,
        max_mb=50,
        timeout_s=10,
        format_only=True,
    )

    assert answer["format"] == "tilda"


@pytest.mark.asyncio
async def test_the_full_probe_still_says_which_step_it_is(
    monkeypatch, tmp_path
) -> None:
    answer = await _probe(monkeypatch, tmp_path, YML)

    assert answer["stage"] == feed_probe.STAGE_FULL
    assert answer["products"] == 2


# ── Выгрузка из нескольких файлов (Transistor) ────────────────────────────
#
# Проверка ссылки отвечает на вопрос «что это». Считать товары у такой
# выгрузки значит скачать 112 МБ и четыре справочника — минуты ожидания в
# запросе, который человек нажал, чтобы просто сохранить источник. Считаем их
# при первой синхронизации, где на это есть время и своя очередь.

_TRANSISTOR_HEAD = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<data version="3.00" created="2026-09-09T00:00:00+03:00">\n'
    b"  <product>\n    <article>018981</article>"
)

_TRANSISTOR_URL = "https://assets.transistor.ru/catalog/v3/sites/products.xml"


def _counting_fetch(seen: list):
    async def fetch(url, *, dest_path, max_mb, timeout_s, head_bytes=None, cookie=None):
        seen.append((str(url), cookie))
        Path(dest_path).write_bytes(_TRANSISTOR_HEAD)
        return FetchResult(path=Path(dest_path), sha256="x", content_type="")

    return fetch


@pytest.mark.asyncio
async def test_checking_the_link_does_not_download_the_whole_export(monkeypatch, tmp_path):
    seen: list = []
    monkeypatch.setattr(feed_probe, "fetch_feed", _counting_fetch(seen))

    answer = await feed_probe.probe(
        _TRANSISTOR_URL, slug="transistor", dest_dir=tmp_path, max_mb=10, timeout_s=5
    )

    assert len(seen) == 1, "хватило начала файла — справочники и товары не качаем"
    assert answer["reason"] is None
    assert answer["stage"] == "format"
    assert answer["importer_slug"] == "transistor"
    assert answer["products"] is None


@pytest.mark.asyncio
async def test_the_answer_says_when_products_will_be_counted(monkeypatch, tmp_path):
    """Молчание тут читалось бы как «товаров нет»."""
    monkeypatch.setattr(feed_probe, "fetch_feed", _counting_fetch([]))

    answer = await feed_probe.probe(
        _TRANSISTOR_URL, slug="transistor", dest_dir=tmp_path, max_mb=10, timeout_s=5
    )

    assert "синхрониз" in (answer["message"] or "")


@pytest.mark.asyncio
async def test_the_check_still_carries_the_session_cookie(monkeypatch, tmp_path):
    """Без куки этот сервер отвечает 403 даже на первые байты."""
    seen: list = []
    monkeypatch.setattr(feed_probe, "fetch_feed", _counting_fetch(seen))

    await feed_probe.probe(
        _TRANSISTOR_URL,
        slug="transistor",
        dest_dir=tmp_path,
        max_mb=10,
        timeout_s=5,
        cookie="authToken=tok-42",
    )

    assert seen == [(_TRANSISTOR_URL, "authToken=tok-42")]


@pytest.mark.asyncio
async def test_probe_leaves_nothing_behind(monkeypatch, tmp_path):
    monkeypatch.setattr(feed_probe, "fetch_feed", _counting_fetch([]))

    await feed_probe.probe(
        _TRANSISTOR_URL, slug="transistor", dest_dir=tmp_path, max_mb=10, timeout_s=5
    )

    assert list(tmp_path.iterdir()) == []
