"""Проба ссылки: что мы прочитаем по ней — до создания источника (NEC-545).

Сегодня узнать это можно единственным способом: завести источник и дождаться
прогона. Стоимость такой проверки видна на компании 41: не поняв, работает ли
общий фид, она завела девять источников по одному на категорию, каждый с
`delete_missing`, и каждый синк удалял товары соседей. Плохой ответ на вопрос
«а что там внутри» стал причиной потери данных.

Проба отвечает на тот же вопрос за один запрос и **ничего не пишет**: ни
источника, ни задачи, ни заявки. Скачанный файл удаляется здесь же — задачи за
ним нет, и убрать его больше некому.

Ответов не два, а семь, и это не дробление ради дробления: у каждого свой
выход, и слив их в «не получилось», экран потерял бы ровно то, ради чего пробу
и заводили.

* «прочитали» — числа и примеры, дальше обычное создание источника;
* `EMPTY` — прочитали, а товаров ноль. Формат ни при чём;
* `UNREADABLE` — формат наш, файл битый. Чинит поставщик;
* `NOT_A_FEED` — по ссылке страница магазина. Чинится другой ссылкой;
* `NO_PARSER` — формат назвали (1С), читать по ссылке не умеем. Заявка;
* `FORMAT_UNKNOWN` — не узнали вовсе. Заявка плюс образец в ней;
* `FETCH_FAILED` / `FETCH_RETRY` — не открылось навсегда и не открылось
  сейчас. Первое чинит компания, второе — время;
* `BAD_URL` / `DRIVE_FOLDER` — до сети не дошли: в ссылке не хватает
  обязательного параметра либо это папка Google Диска, которую подключает
  поддержка. Скачивать тут нечего, а сказать есть что.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from uuid import uuid4

from catalog_importer.importers.registry import get_import_parser
from catalog_importer.importers.xlsx.product_row import (
    ImportValidationError,
    IssueCode,
    ParseIssue,
)
from catalog_importer.services import feed_sniff
from catalog_importer.services.feed_fetcher import (
    FeedFetchError,
    FeedFetchRetriable,
    fetch_feed,
)
from catalog_importer.services.feed_url import PERSONAL_FORKS, TILDA_FAMILY_SLUGS
from catalog_importer.services.tilda_fetcher import fetch_tilda_feed

# Причины. `None` в поле `reason` означает «прочитали и посчитали».
FETCH_FAILED = "fetch_failed"
FETCH_RETRY = "fetch_retry"
NOT_A_FEED = "not_a_feed"
NO_PARSER = "no_parser"
FORMAT_UNKNOWN = "format_unknown"
UNREADABLE = "unreadable"
EMPTY = "empty"
BAD_URL = "bad_url"
DRIVE_FOLDER = "drive_folder"

# Ступени. Полная проба качает фид целиком и разбирает его — до полуминуты, и
# всё это время на экране ничего. Первый вопрос при этом дешёвый и отвечается по
# первой строке: «что это вообще». Поэтому спрашиваем дважды, и незнакомый
# формат до второго шага не доходит вовсе: разбирать его мы всё равно не станем,
# а фид бывает на полсотни мегабайт.
STAGE_FORMAT = "format"
STAGE_FULL = "full"

# Сколько байт начала читаем ради опознания формата. Файл может быть на
# полсотни мегабайт, а корневой элемент лежит в первой строке.
_HEAD_BYTES = 4096

# Сколько примеров показываем. Столько же, сколько в подборе правил
# (`rule_preview._SAMPLES`), и по той же причине: три строки сверяются с
# витриной глазами, триста пролистываются.
_SAMPLES = 3


async def probe(
    url: str,
    *,
    slug: str,
    dest_dir: str | Path,
    max_mb: int,
    timeout_s: float,
    format_only: bool = False,
    cookie: str | None = None,
) -> dict:
    """Скачивает фид во временный файл, опознаёт формат и считает товары.

    `slug` — парсер, выведенный по ссылке и правам компании
    (`intake._resolve_feed_slug`). Он решает, КАКОЙ качалкой ходить: Tilda
    отдаёт каталог срезами, и обычная привезла бы первую страницу. А вот чем
    разбирать, решает уже содержимое: домен ошибается регулярно, в том и была
    беда.
    """
    # Каталог загрузок заводит воркер (`storage/uploads.save_upload`), а проба
    # идёт в процессе API, и на свежем контейнере его там ещё нет. Первая же
    # проба падала бы FileNotFoundError, то есть пятисоткой: компания прочитала
    # бы её как «дело в моей ссылке».
    folder = Path(dest_dir)
    # Каталог на пробу, а не файл: выгрузка бывает из нескольких файлов
    # (`ImportParser.companion_files`), и справочники обязаны лечь РЯДОМ с
    # товарами под своими именами. В общей папке загрузок две параллельные
    # пробы затоптали бы друг другу `groups.xml`.
    work = folder / f"probe-{uuid4().hex}"
    work.mkdir(parents=True, exist_ok=True)
    dest = work / "feed"
    stage = STAGE_FORMAT if format_only else STAGE_FULL
    try:
        # На первом шаге к Tilda ходим обычной качалкой: склейка срезов нужна
        # для счёта, а на вопрос «что это» отвечает первая страница ответа.
        slices = slug in TILDA_FAMILY_SLUGS and not format_only
        try:
            if slices:
                result = await fetch_tilda_feed(
                    url, dest_path=dest, max_mb=max_mb, timeout_s=timeout_s
                )
            else:
                result = await fetch_feed(
                    url,
                    dest_path=dest,
                    max_mb=max_mb,
                    timeout_s=timeout_s,
                    head_bytes=_HEAD_BYTES if format_only else None,
                    cookie=cookie,
                )
        except FeedFetchRetriable as exc:
            return answer(FETCH_RETRY, message=str(exc), stage=stage)
        except FeedFetchError as exc:
            return answer(FETCH_FAILED, message=str(exc), stage=stage)

        path = Path(result.path)
        head = _read_head(path)
        sample = feed_sniff.head_text(head)
        found = feed_sniff.sniff_feed_format(head)

        if found is None:
            return answer(FORMAT_UNKNOWN, head=sample, stage=stage)
        if found is feed_sniff.HTML:
            return answer(NOT_A_FEED, found=found, head=sample, stage=stage)
        if found.slug is None:
            return answer(NO_PARSER, found=found, head=sample, stage=stage)

        use = slug if _same_family(slug, found.slug) else found.slug
        if format_only:
            # Формат назвали, и на этом первый шаг кончается. Дальше экран
            # спрашивает второй раз — уже про товары.
            return answer(None, found=found, slug=use, stage=STAGE_FORMAT)

        parser = get_import_parser(use)
        if parser.companion_files:
            # Формат приезжает несколькими файлами, и посчитать товары значит
            # скачать выгрузку целиком: у Arlight это 112 МБ плюс четыре
            # справочника. Человек нажал «проверить ссылку», чтобы сохранить
            # источник, а не чтобы ждать минуты — и ждать пришлось бы в
            # HTTP-запросе, который вдобавок рвётся по таймауту шлюза.
            #
            # Товары считаются при первой синхронизации: там на это есть
            # время, своя очередь и понятное место для ошибки. Об этом надо
            # сказать вслух — молчание про числа читается как «товаров нет».
            return answer(
                None,
                found=found,
                slug=use,
                stage=STAGE_FORMAT,
                message=(
                    "Товары посчитаем при первой синхронизации: "
                    "выгрузка большая, и качать её ради проверки ссылки незачем"
                ),
            )
        typed = path.with_suffix(parser.download_suffix)
        if typed != path:
            path.rename(typed)


        try:
            numbers = await asyncio.to_thread(read_feed, typed, use)
        except ImportValidationError as exc:
            # Формат мы узнали, а файл всё равно не читается: это не «мы такого
            # не знаем», и предлагать разбор здесь нечего — чинит поставщик.
            return answer(
                UNREADABLE, found=found, slug=use, head=sample, message=str(exc), stage=stage
            )

        reason = EMPTY if numbers["products"] == 0 else None
        return answer(reason, found=found, slug=use, head=sample, stage=stage, **numbers)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def read_feed(path: str | Path, slug: str) -> dict:
    """Числа фида: сколько товаров прочиталось, у скольких цена и артикул.

    `products` — прочитанные строки, а не «сколько всего в файле». Строки,
    которые парсер отбросил, стоят рядом отдельным числом: «нашли 202 товара»
    на фиде из 223 это правда, из которой компания сделает неверный вывод, а
    сложить их в одно число значило бы пообещать 223 приехавших товара.

    Отброшенные считаем по СТРОКАМ, а не по замечаниям: у одной строки их
    бывает несколько сразу (нет и артикула, и цены), и сумма замечаний
    насчитала бы товаров больше, чем есть в файле.
    """
    parser = get_import_parser(slug)
    rows, issues = parser.parse_file(path)
    blocking = [
        issue for issue in issues if not isinstance(issue, ParseIssue) or issue.blocking
    ]
    return {
        "products": len(rows),
        "with_price": sum(1 for row in rows if row.price is not None),
        "with_sku": sum(1 for row in rows if row.sku),
        "skipped": len(_subjects(blocking)),
        "without_price": len(_subjects(blocking, IssueCode.PRICE_MISSING)),
        "without_sku": len(_subjects(blocking, IssueCode.SKU_MISSING)),
        "samples": [
            {
                "sku": row.sku,
                "name": row.name,
                "price": _price(row.price),
            }
            for row in rows[:_SAMPLES]
        ],
    }


def _price(value) -> str | None:
    """Цена строкой, как её прочтёт человек.

    Строкой, а не числом: 0.001 кг сахара не должен доехать до экрана как
    0.0009999999. Но `str(Decimal)` возвращает масштаб выгрузки дословно, и
    живой каталог Tilda отдавал «7500.0000» — рядом со знаком рубля это
    читается как что угодно, только не цена. Снимаем нули хвоста, значащие
    знаки оставляем. `format(..., "f")` вместо `normalize()`: тот превращает
    7500 в 7.5E+3.
    """
    if value is None:
        return None
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _subjects(issues, code: str | None = None) -> set[str]:
    """Строки, о которых идёт речь. Замечание без `subject` считаем отдельным:
    иначе десяток безымянных отказов схлопнулся бы в один."""
    found: set[str] = set()
    for index, issue in enumerate(issues):
        if not isinstance(issue, ParseIssue):
            found.add(f"#{index}")
            continue
        if code is not None and str(issue.code) != code:
            continue
        found.add(issue.subject or f"#{index}")
    return found


def _same_family(resolved: str, sniffed: str) -> bool:
    """Слаг из прав компании и слаг из содержимого — про один формат.

    По содержимому покомпанийный форк не отличить: `sonandsova` это тот же JSON
    Tilda. Взяв слаг из пробы буквально, мы бы считали каталог общими правилами
    и показали компании, у которой цена лежит в описании, ноль цен.
    """
    return resolved == sniffed or PERSONAL_FORKS.get(resolved) == sniffed


def answer(
    reason: str | None,
    *,
    stage: str = STAGE_FULL,
    found: feed_sniff.FeedFormat | None = None,
    slug: str | None = None,
    head: str | None = None,
    message: str | None = None,
    products: int | None = None,
    with_price: int | None = None,
    with_sku: int | None = None,
    skipped: int | None = None,
    without_price: int | None = None,
    without_sku: int | None = None,
    samples: list | None = None,
) -> dict:
    """Один и тот же набор полей на все семь исходов.

    Числа по умолчанию `null`, а не ноль. «Товаров ноль» и «мы их не считали» —
    разные новости, и вторая на месте первой отправит компанию искать пропажу,
    которой нет.
    """
    return {
        "stage": stage,
        "reason": reason,
        "format": found.key if found else None,
        "format_label": found.label if found else None,
        "importer_slug": slug,
        "products": products,
        "with_price": with_price,
        "with_sku": with_sku,
        "skipped": skipped,
        "without_price": without_price,
        "without_sku": without_sku,
        "samples": samples or [],
        "head": head,
        "message": message,
    }


def _read_head(path: Path) -> bytes:
    with path.open("rb") as fh:
        return fh.read(_HEAD_BYTES)


def _unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
