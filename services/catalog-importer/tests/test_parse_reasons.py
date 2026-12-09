"""Группировка построчных ошибок разбора в человеческую причину."""

from catalog_importer.importers.xlsx.product_row import ParseIssue
from catalog_importer.workers.pipeline.parse_reasons import (
    parse_failure_text,
    summarize_parse_errors,
)

# Ошибки ровно того вида, на котором это написано: у магазина на Tilda цена
# лежит в описании, а не в поле цены, и все 144 отказа — один и тот же.
_PRICE_ERRORS = [f"Товар {100 + i}: цена — цена пуста" for i in range(144)]


def test_groups_identical_reasons_with_a_count():
    [top] = summarize_parse_errors(_PRICE_ERRORS)
    assert top["reason"] == "цена — цена пуста"
    assert top["count"] == 144
    # примеров ровно столько, чтобы было что поискать в своей выгрузке
    assert top["samples"] == ["Товар 100", "Товар 101", "Товар 102"]


def test_most_common_reason_goes_first():
    errors = [
        "Товар 1: пустой title",
        "Товар 2: цена — цена пуста",
        "Товар 3: цена — цена пуста",
    ]
    reasons = summarize_parse_errors(errors)
    assert [r["reason"] for r in reasons] == ["цена — цена пуста", "пустой title"]
    assert [r["count"] for r in reasons] == [2, 1]


def test_line_without_the_expected_shape_is_kept_whole():
    """Потерять причину хуже, чем не сгруппировать её."""
    [only] = summarize_parse_errors(["совершенно свободный текст"])
    assert only["reason"] == "совершенно свободный текст"
    assert only["count"] == 1
    assert only["samples"] == []


def test_no_errors_no_reasons():
    assert summarize_parse_errors([]) == []
    assert parse_failure_text([]) == "Не удалось распарсить ни одной строки"


def test_text_names_the_reason_when_it_explains_everything():
    text = parse_failure_text(_PRICE_ERRORS)
    assert text == "Не удалось распарсить ни одной строки: у всех 144 строк — цена — цена пуста"


def test_text_shows_the_share_when_reasons_differ():
    errors = ["Товар 1: пустой title", *_PRICE_ERRORS]
    text = parse_failure_text(errors)
    assert "чаще всего — цена — цена пуста (144 из 145)" in text


# --- Коды причин (NEC-548) -------------------------------------------------
#
# Причина группировалась по человеческому тексту: `_split` резал «Товар X:
# цена — цена пуста» по первому «: » и считал хвост причиной. Экран из такой
# причины не может вывести действие, а правка формулировки в парсере задним
# числом ломает группировку. Поэтому у ошибки появился код.


def test_issue_renders_as_the_line_it_replaces():
    """Строка в stats.parse_errors обязана остаться прежней: её читают оба фронта."""
    issue = ParseIssue(code="price_missing", subject="Товар 178375301304", text="цена — цена пуста")
    assert str(issue) == "Товар 178375301304: цена — цена пуста"


def test_issue_without_subject_is_just_its_text():
    assert str(ParseIssue(code="format_unknown", text="файл не разобрался")) == "файл не разобрался"


def test_reason_carries_the_code():
    [top] = summarize_parse_errors(
        [
            ParseIssue(code="price_missing", subject=f"Товар {i}", text="цена — цена пуста")
            for i in range(3)
        ]
    )
    assert top["code"] == "price_missing"
    assert top["reason"] == "цена — цена пуста"
    assert top["count"] == 3


def test_one_code_stays_one_reason_even_when_the_wording_differs():
    """Ровно то, чего не умел текстовый разбор: два текста, одна причина.

    Парсер Tilda пишет «цена — цена пуста» для товара и «вариант X без цены»
    для варианта. Для человека это одна беда и один выход, а группировка по
    тексту показывала две строки и делила счётчик.
    """
    issues = [
        *[
            ParseIssue(code="price_missing", subject=f"Товар {i}", text="цена — цена пуста")
            for i in range(5)
        ],
        *[
            ParseIssue(code="price_missing", subject=f"Товар {i}", text="вариант 7 без цены")
            for i in range(3)
        ],
    ]
    [only] = summarize_parse_errors(issues)
    assert only["count"] == 8
    # подписью становится самая частая формулировка
    assert only["reason"] == "цена — цена пуста"


def test_legacy_strings_still_group_and_get_an_unknown_code():
    """Старые задачи в БД и вызовы из пайплайна отдают строки, не объекты."""
    [top] = summarize_parse_errors(_PRICE_ERRORS)
    assert top["code"] == "unknown"
    assert top["reason"] == "цена — цена пуста"
    assert top["count"] == 144


def test_all_reasons_on_request():
    """Предел в две причины — размер плашки в карточке фида, а не свойство отчёта.

    Экрану разбора ошибок нужны все: иначе третья по массовости беда не имеет
    на сайте ни одного места, где её видно.
    """
    issues = [
        *[
            ParseIssue(code="price_missing", text="цена пуста", subject=f"Товар {i}")
            for i in range(5)
        ],
        *[
            ParseIssue(code="sku_missing", text="нет артикула", subject=f"Товар {i}")
            for i in range(3)
        ],
        *[
            ParseIssue(code="name_missing", text="пустое название", subject=f"Товар {i}")
            for i in range(2)
        ],
    ]
    assert [r["code"] for r in summarize_parse_errors(issues)] == ["price_missing", "sku_missing"]
    assert [r["code"] for r in summarize_parse_errors(issues, limit=None)] == [
        "price_missing",
        "sku_missing",
        "name_missing",
    ]
