"""Человеческая причина, почему строки фида не разобрались.

`parse_errors` копятся построчно («Товар 178375301304: цена — цена пуста») и
лежат в `jobs.stats`, куда никто, кроме разработчика с доступом к БД, не
заглядывает. Компания видела только «Не удалось распарсить ни одной строки» —
формулировку, из которой не следует ни что чинить, ни у себя ли чинить.

Живой пример, с которого это написано: у магазина на Tilda 144 товара из 223
не имеют цены в поле цены (она у них написана текстом в описании). Все 144
ошибки — одна и та же, и назвать её один раз с числом полезнее, чем 144 раза
поимённо.

Причина считается по **коду** (`ParseIssue.code`), а не по тексту. Текстом
считать нельзя по двум причинам: одна и та же беда бывает сформулирована
по-разному («цена — цена пуста» у товара, «вариант 7 без цены» у варианта), и
тогда счётчик делится пополам; а экран из текста не может вывести действие —
он не отличает «нет цены», которую чинит продавец, от «сломан XML», который
чиним мы.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from catalog_importer.importers.xlsx.product_row import ParseIssue

# Сколько разных причин показываем по умолчанию. Больше двух в плашку карточки
# фида не влезает. Экран разбора ошибок просит `limit=None` и получает все.
_TOP_REASONS = 2

# Максимум примеров артикулов на причину: их роль — дать компании, что искать у
# себя в выгрузке, а не перечислить всё.
_SAMPLES_PER_REASON = 3

# Код строки, приехавшей без кода: задача, разобранная до появления кодов, или
# вызов, который отдаёт готовые строки.
UNKNOWN_CODE = "unknown"

# Сколько построчных ошибок кладём в отчёт объектами.
#
# Предел нужен, потому что `stats` это jsonb в строке задачи: каталог, сломанный
# целиком, дал бы мегабайты на каждую попытку синхронизации. Показывать столько
# всё равно нечего — за первой сотней человек уходит чинить выгрузку, а не
# листать. Обрезание видно на экране (`parse_issues_truncated`), а счётчики
# причин считаются по ВСЕМУ списку: обрезан список, а не число.
_MAX_ISSUE_ROWS = 1000


def _split(error: str) -> tuple[str, str]:
    """Разбивает «Товар <id>: <причина>» на (что, причина).

    Формат задают сами парсеры, и он у них общий. Если строка ему не следует,
    считаем причиной всю строку — тогда она просто не сгруппируется с другими,
    и это лучше, чем потерять её.
    """
    head, separator, tail = error.partition(": ")
    if not separator:
        return "", error.strip()
    return head.strip(), tail.strip()


def _as_issue(error: ParseIssue | str) -> ParseIssue:
    if isinstance(error, ParseIssue):
        return error
    subject, reason = _split(str(error))
    return ParseIssue(code=UNKNOWN_CODE, text=reason, subject=subject)


def _group_key(issue: ParseIssue) -> tuple[str, str]:
    """Что считается одной причиной.

    У кодированной ошибки — код: «нет цены» остаётся одной причиной, как бы
    парсер ни сформулировал её для товара и для варианта.

    У строки без кода единственная identity — её собственный текст. Свалить
    «пустой title» и «цена пуста» в одну кучу «unknown» было бы хуже, чем не
    группировать вовсе: компания увидела бы одно число вместо двух разных бед.
    """
    return (issue.code, "") if issue.code != UNKNOWN_CODE else (issue.code, issue.text)


def summarize_parse_errors(
    parse_errors: list[ParseIssue | str],
    *,
    limit: int | None = _TOP_REASONS,
) -> list[dict]:
    """Группирует построчные ошибки в причины: `[{code, reason, count, samples}]`.

    Отсортировано по убыванию количества — самая массовая причина первой,
    потому что чинить обычно надо именно её.

    `limit=None` отдаёт все причины: предел в две штуки — это размер плашки в
    карточке фида, а не свойство отчёта.
    """
    if not parse_errors:
        return []

    counter: Counter[tuple[str, str]] = Counter()
    wordings: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    samples: dict[tuple[str, str], list[str]] = {}
    for error in parse_errors:
        issue = _as_issue(error)
        key = _group_key(issue)
        counter[key] += 1
        wordings[key][issue.text] += 1
        bucket = samples.setdefault(key, [])
        if issue.subject and len(bucket) < _SAMPLES_PER_REASON:
            bucket.append(issue.subject)

    ranked = counter.most_common() if limit is None else counter.most_common(limit)
    return [
        {
            "code": key[0],
            # Подписью причины становится самая частая её формулировка: под
            # одним кодом их бывает несколько, а показать надо ту, которую
            # компания чаще всего увидит у себя.
            "reason": wordings[key].most_common(1)[0][0],
            "count": count,
            "samples": samples.get(key, []),
        }
        for key, count in ranked
    ]


def list_parse_issues(
    parse_errors: list[ParseIssue | str],
    *,
    limit: int = _MAX_ISSUE_ROWS,
) -> tuple[list[dict], bool]:
    """Построчные ошибки объектами: `([{code, subject, text}], обрезано ли)`.

    Это то, чего не хватало экрану разбора причины. `stats.parse_errors` — уже
    склеенные строки, и код в них потерян; сгруппировать их обратно можно
    только по тексту, а одна и та же беда бывает сформулирована по-разному для
    товара и для варианта — счётчик делится пополам ровно там, где человек
    смотрит, что чинить.
    """
    rows = [
        {
            "code": issue.code,
            "subject": issue.subject,
            "text": issue.text,
            # Название и артикул — то, по чему компания найдёт товар у себя.
            # Пустые, когда парсер их в этот момент не знает: строка, не
            # разобравшаяся целиком, названия не имеет.
            "sku": issue.sku,
            "name": issue.name,
            # Товар записан или нет. Без этого экран печатал «на витрину не
            # попали» над списком, половина которого на витрине стоит.
            "blocking": issue.blocking,
        }
        for issue in (_as_issue(error) for error in parse_errors[:limit])
    ]
    return rows, len(parse_errors) > limit


def parse_failure_text(parse_errors: list[ParseIssue | str]) -> str:
    """Текст для карточки фида, когда не разобралась ни одна строка."""
    base = "Не удалось распарсить ни одной строки"
    reasons = summarize_parse_errors(parse_errors)
    if not reasons:
        return base

    total = len(parse_errors)
    top = reasons[0]
    # Одна причина на всё — называем её без доли, доля тут ничего не добавляет.
    if top["count"] == total:
        return f"{base}: у всех {total} строк — {top['reason']}"
    return f"{base}: чаще всего — {top['reason']} ({top['count']} из {total})"
