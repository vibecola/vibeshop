import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.clients.gptunnel import GptunnelError
from app.services.procurement_categorizer import (
    MAX_PARSED_POSITIONS,
    RequestCategorizer,
    build_catalog,
    build_category_options,
    build_messages,
    build_split_messages,
    clean_title,
    parse_category_answer,
    parse_split_answer,
    parse_text,
    provisional_title,
    split_by_lines,
)

ROWS = [
    {"id": 7, "name": "Освещение", "parent_id": None, "is_verified": True},
    {"id": 260, "name": "Люстры и подвесные светильники", "parent_id": 7, "is_verified": True},
    {"id": 319, "name": "Недвижимость", "parent_id": None, "is_verified": True},
    {"id": 900, "name": "Квартиры", "parent_id": 319, "is_verified": True},
]


def test_catalog_lists_paths_and_skips_real_estate():
    text, ids = build_catalog(ROWS)
    assert "260 | Освещение › Люстры и подвесные светильники" in text
    assert ids == frozenset({7, 260})
    assert "Недвижимость" not in text and 900 not in ids


def test_unverified_real_estate_root_still_excludes_verified_child():
    rows = [dict(r) for r in ROWS]
    rows[2]["is_verified"] = False
    text, ids = build_catalog(rows)
    assert 900 not in ids and "Квартиры" not in text


def test_verified_child_of_unverified_parent_keeps_full_path():
    rows = [dict(r) for r in ROWS]
    rows[0]["is_verified"] = False
    text, ids = build_catalog(rows)
    assert ids == frozenset({260})
    assert "260 | Освещение › Люстры и подвесные светильники" in text
    assert "7 |" not in text


@pytest.mark.parametrize(
    "answer,expected",
    [("260", 260), ("Категория: 260.", 260), ("0", None), ("999999", None), ("не знаю", None), ("-7", None)],
)
def test_parse_answer(answer, expected):
    assert parse_category_answer(answer, frozenset({7, 260})) == expected


def test_messages_flatten_newlines_and_add_retry_suffix():
    msgs = build_messages("CAT", "Люстра латунь\nдо 90 см", retry=True)
    assert msgs[1]["content"] == "Заявка: Люстра латунь до 90 см"
    assert msgs[0]["content"].endswith("Отвечай только id из списка.")


def test_messages_without_retry():
    msgs = build_messages("CAT", "Люстра", retry=False)
    assert msgs[1]["content"] == "Заявка: Люстра"
    assert msgs[0]["content"].endswith("CAT")


# ---------------------------------------------------------------------------
# Разбор текста на позиции
# ---------------------------------------------------------------------------

VALID = frozenset({7, 260})


def test_split_messages_carry_catalog_and_raw_text():
    msgs = build_split_messages("CAT", "  люстра\nи два кресла  ")
    assert msgs[0]["content"].endswith("CAT") and '"positions"' in msgs[0]["content"]
    assert msgs[1]["content"] == "люстра\nи два кресла"  # строки не склеиваются: по ним модель видит список


def test_split_answer_plain_json():
    answer = '{"title": "Свет в гостиную", "positions": [{"text": "Люстра", "category_id": 260}]}'
    assert parse_split_answer(answer, VALID) == ("Свет в гостиную", [{"text": "Люстра", "category_id": 260}])


def test_split_answer_inside_markdown_fence_and_chatter():
    answer = (
        "Конечно! Вот разбор:\n```json\n"
        '{"title": "Свет", "positions": [{"text": "Люстра", "category_id": 260}]}\n'
        "```\nОбращайтесь."
    )
    assert parse_split_answer(answer, VALID) == ("Свет", [{"text": "Люстра", "category_id": 260}])


@pytest.mark.parametrize(
    "answer",
    [
        None,
        "",
        "не знаю",
        "{не json}",
        "}{",
        "[1, 2]",
        '{"title": "Свет"}',
        '{"positions": "Люстра"}',
        '{"positions": []}',
        '{"positions": [{"text": "   "}, {"category_id": 260}, "Люстра", {"text": 5}]}',
    ],
)
def test_split_answer_garbage_is_none(answer):
    assert parse_split_answer(answer, VALID) is None


@pytest.mark.parametrize(
    "category,expected",
    [
        (260, 260), ("260", 260), (" 7 ", 7), (999, None), (0, None), (None, None), (True, None),
        ("люстры", None), (2.0, None),
    ],
)
def test_split_answer_category_outside_catalog_is_undefined_not_fatal(category, expected):
    import json

    answer = json.dumps({"positions": [{"text": "Люстра", "category_id": category}]})
    assert parse_split_answer(answer, VALID) == (None, [{"text": "Люстра", "category_id": expected}])


def test_split_answer_without_category_key():
    assert parse_split_answer('{"positions": [{"text": "Люстра"}]}', VALID) == (
        None,
        [{"text": "Люстра", "category_id": None}],
    )


def test_split_answer_drops_duplicates_and_empties_and_flattens_spaces():
    answer = (
        '{"positions": [{"text": " Люстра \\n латунная ", "category_id": 260}, {"text": ""},'
        ' {"text": "люстра ЛАТУННАЯ", "category_id": 7}, {"text": "Бра", "category_id": 7}]}'
    )
    _, positions = parse_split_answer(answer, VALID)
    assert positions == [{"text": "Люстра латунная", "category_id": 260}, {"text": "Бра", "category_id": 7}]


def test_split_answer_rejects_long_text_and_position_count_without_truncating():
    import json

    items = [{"text": f"Товар {i} " + "я" * 600, "category_id": 7} for i in range(MAX_PARSED_POSITIONS + 5)]
    assert parse_split_answer(json.dumps({"positions": items}), VALID) is None
    short = [{"text": f"Товар {i}", "category_id": 7} for i in range(MAX_PARSED_POSITIONS + 1)]
    assert parse_split_answer(json.dumps({"positions": short}), VALID) is None


@pytest.mark.parametrize(
    "title,expected",
    [("«Свет в гостиную».", "Свет в гостиную"), ("", None), ("я" * 61, None), (5, None), (None, None)],
)
def test_split_answer_title_goes_through_clean_title(title, expected):
    import json

    answer = json.dumps({"title": title, "positions": [{"text": "Люстра", "category_id": 260}]})
    assert parse_split_answer(answer, VALID)[0] == expected


def test_split_by_lines_strips_list_markers():
    text = "- люстра в гостиную\n• бра\n1. диван угловой\n2) стол\n\n   \n* ковёр\n— торшер"
    assert [p["text"] for p in split_by_lines(text)] == [
        "люстра в гостиную", "бра", "диван угловой", "стол", "ковёр", "торшер",
    ]
    assert all(p["category_id"] is None for p in split_by_lines(text))


def test_split_by_lines_keeps_a_quantity_without_a_dot():
    """«2 кресла» — количество, а не номер пункта: число без точки и скобки не снимается."""
    assert [p["text"] for p in split_by_lines("2 кресла\n10 стульев\n3. 4 табурета")] == [
        "2 кресла", "10 стульев", "4 табурета",
    ]


def test_split_by_lines_single_line_flattens_spaces_and_limits():
    assert split_by_lines("  нужна   люстра и два кресла ") == [
        {"text": "нужна люстра и два кресла", "category_id": None}
    ]
    many = "\n".join(f"товар {i}" for i in range(MAX_PARSED_POSITIONS + 10))
    assert len(split_by_lines(many)) == MAX_PARSED_POSITIONS + 10
    assert split_by_lines("я" * 700)[0]["text"] == "я" * 700


@pytest.mark.asyncio
async def test_parse_text_recognized():
    ask = AsyncMock(return_value='{"title": "Свет", "positions": [{"text": "Люстра", "category_id": 260}]}')
    assert await parse_text(MagicMock(), "нужна люстра", ask=ask) == (
        "Свет", [{"text": "Люстра", "category_id": 260}], True,
    )
    system, user = ask.await_args.args[0]
    assert "260 | Освещение › Люстры" in system["content"] and user["content"] == "нужна люстра"


@pytest.mark.asyncio
async def test_parse_text_without_title_takes_first_position():
    ask = AsyncMock(return_value='{"positions": [{"text": "Люстра латунная", "category_id": 999}]}')
    assert await parse_text(MagicMock(), "нужна люстра", ask=ask) == (
        "Люстра латунная", [{"text": "Люстра латунная", "category_id": None}], True,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [GptunnelError("down"), ValueError("boom")])
async def test_parse_text_falls_back_to_lines_when_model_fails(error):
    ask = AsyncMock(side_effect=error)
    title, positions, recognized = await parse_text(MagicMock(), "- люстра\n- 2 кресла", ask=ask)
    assert recognized is False and title == "люстра"
    assert positions == [{"text": "люстра", "category_id": None}, {"text": "2 кресла", "category_id": None}]


@pytest.mark.asyncio
async def test_parse_text_falls_back_to_lines_on_unusable_answer():
    title, positions, recognized = await parse_text(MagicMock(), "люстра", ask=AsyncMock(return_value="не знаю"))
    assert (title, positions, recognized) == ("люстра", [{"text": "люстра", "category_id": None}], False)


@pytest.mark.asyncio
async def test_parse_text_with_empty_catalog_does_not_ask(monkeypatch):
    from app.services import procurement_categorizer as m

    monkeypatch.setattr(m.catalog_cache, "get", AsyncMock(return_value=("", frozenset())))
    ask = AsyncMock()
    assert (await parse_text(MagicMock(), "люстра", ask=ask))[2] is False
    ask.assert_not_awaited()


@pytest.mark.asyncio
async def test_parse_text_survives_a_dead_catalog(monkeypatch):
    from app.services import procurement_categorizer as m

    monkeypatch.setattr(m.catalog_cache, "get", AsyncMock(side_effect=RuntimeError("db gone")))
    assert await parse_text(MagicMock(), "люстра", ask=AsyncMock()) == (
        "люстра", [{"text": "люстра", "category_id": None}], False,
    )


# ---------------------------------------------------------------------------
# Фоновый проход по одной позиции
# ---------------------------------------------------------------------------

REQUEST_ID = 1


def _position(**over):
    return {
        "id": REQUEST_ID, "request_id": REQUEST_ID, "text": "Люстра", "category_source": "pending",
        "category_attempts": 0, "specialist_id": 4,
    } | over


@pytest.fixture
def repo():
    r = MagicMock()
    r.get_request_for_categorization = AsyncMock(return_value=_position())
    r.set_request_category = AsyncMock(return_value=True)
    r.mark_request_category_failed = AsyncMock(return_value=True)
    r.list_pending_request_ids = AsyncMock(return_value=[REQUEST_ID])
    r.list_unnotified_request_ids = AsyncMock(return_value=[])
    return r


@pytest.fixture(autouse=True)
def journal(monkeypatch):
    from app.services import procurement_categorizer as m

    mock = AsyncMock()
    monkeypatch.setattr(m, "record_user_activity", mock)
    return mock


@pytest.fixture(autouse=True)
def catalog(monkeypatch):
    from app.services import procurement_categorizer as m

    monkeypatch.setattr(
        m.catalog_cache, "get",
        AsyncMock(return_value=("7 | Освещение\n260 | Освещение › Люстры", frozenset({7, 260}))),
    )


@pytest.mark.asyncio
async def test_valid_answer_sets_ai_category_and_fires_hook_with_request_id(repo, journal):
    hook = AsyncMock()
    ask = AsyncMock(return_value="260")
    c = RequestCategorizer(MagicMock(), repo, ask=ask, on_categorized=hook)
    assert await c.categorize(REQUEST_ID) == "ai"
    repo.set_request_category.assert_awaited_once_with(REQUEST_ID, 260, 1)
    hook.assert_awaited_once_with(REQUEST_ID)  # рассылка работает с проектом, не с позицией
    assert ask.await_args.args[0][1]["content"] == "Заявка: Люстра"
    kwargs = journal.await_args.kwargs
    assert kwargs["entity_id"] == REQUEST_ID and kwargs["specialist_id"] == 4
    assert kwargs["metadata"] == {"category_id": 260, "source": "ai"}
    assert kwargs["actor_label"] == "procurement-categorizer"


@pytest.mark.asyncio
async def test_zero_then_valid_uses_second_attempt(repo):
    ask = AsyncMock(side_effect=["0", "260"])
    assert await RequestCategorizer(MagicMock(), repo, ask=ask).categorize(REQUEST_ID) == "ai"
    assert ask.await_count == 2
    assert not ask.await_args_list[0].args[0][0]["content"].endswith("Отвечай только id из списка.")
    assert ask.await_args_list[1].args[0][0]["content"].endswith("Отвечай только id из списка.")
    repo.set_request_category.assert_awaited_once_with(REQUEST_ID, 260, 2)
    repo.mark_request_category_failed.assert_not_awaited()


@pytest.mark.asyncio
async def test_two_bad_answers_mark_failed(repo, journal):
    c = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(return_value="0"))
    assert await c.categorize(REQUEST_ID) == "failed"
    repo.mark_request_category_failed.assert_awaited_once_with(REQUEST_ID, 2)
    repo.set_request_category.assert_not_awaited()
    journal.assert_not_awaited()


@pytest.mark.asyncio
async def test_network_error_marks_failed_without_raising(repo):
    ask = AsyncMock(side_effect=GptunnelError("down"))
    assert await RequestCategorizer(MagicMock(), repo, ask=ask).categorize(REQUEST_ID) == "failed"
    assert ask.await_count == 1  # недоступную нейросеть второй раз не спрашиваем
    repo.mark_request_category_failed.assert_awaited_once_with(REQUEST_ID, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["designer", "ai", "failed"])
async def test_only_pending_position_is_asked(repo, source):
    """Выбор дизайнера нейросеть не перетирает, а решённую позицию не спрашивает заново."""
    repo.get_request_for_categorization.return_value = _position(category_source=source)
    ask = AsyncMock()
    assert await RequestCategorizer(MagicMock(), repo, ask=ask).categorize(REQUEST_ID) == "skipped"
    ask.assert_not_awaited()
    repo.set_request_category.assert_not_awaited()
    repo.mark_request_category_failed.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_position_is_skipped(repo):
    repo.get_request_for_categorization.return_value = None
    ask = AsyncMock()
    assert await RequestCategorizer(MagicMock(), repo, ask=ask).categorize(REQUEST_ID) == "skipped"
    ask.assert_not_awaited()


@pytest.mark.asyncio
async def test_lost_write_skips_and_notifies_nobody(repo, journal):
    """Успел дизайнер или параллельный проход catch_up: проигравший молчит."""
    repo.set_request_category.return_value = False
    on_categorized, on_failed = AsyncMock(), AsyncMock()
    c = RequestCategorizer(
        MagicMock(), repo, ask=AsyncMock(return_value="260"), on_categorized=on_categorized, on_failed=on_failed
    )
    assert await c.categorize(REQUEST_ID) == "skipped"
    on_categorized.assert_not_awaited()
    on_failed.assert_not_awaited()
    journal.assert_not_awaited()
    repo.mark_request_category_failed.assert_not_awaited()


@pytest.mark.asyncio
async def test_unexpected_exception_is_swallowed(repo):
    repo.get_request_for_categorization.side_effect = RuntimeError("db gone")
    assert await RequestCategorizer(MagicMock(), repo, ask=AsyncMock()).categorize(REQUEST_ID) == "failed"


@pytest.mark.asyncio
async def test_unexpected_error_marks_failed_to_stop_retries(repo):
    ask = AsyncMock(side_effect=ValueError("boom"))
    assert await RequestCategorizer(MagicMock(), repo, ask=ask).categorize(REQUEST_ID) == "failed"
    repo.mark_request_category_failed.assert_awaited_once_with(REQUEST_ID, 2)


@pytest.mark.asyncio
async def test_mark_failed_raising_does_not_escape(repo):
    repo.get_request_for_categorization.side_effect = RuntimeError("db gone")
    repo.mark_request_category_failed.side_effect = RuntimeError("db still gone")
    assert await RequestCategorizer(MagicMock(), repo, ask=AsyncMock()).categorize(REQUEST_ID) == "failed"


@pytest.mark.asyncio
async def test_failing_hook_still_reports_ai(repo):
    hook = AsyncMock(side_effect=RuntimeError("mail down"))
    c = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(return_value="260"), on_categorized=hook)
    assert await c.categorize(REQUEST_ID) == "ai"
    repo.mark_request_category_failed.assert_not_awaited()


@pytest.mark.asyncio
async def test_empty_catalog_skips_without_calls(repo, monkeypatch):
    from app.services import procurement_categorizer as m

    monkeypatch.setattr(m.catalog_cache, "get", AsyncMock(return_value=("", frozenset())))
    ask = AsyncMock()
    assert await RequestCategorizer(MagicMock(), repo, ask=ask).categorize(REQUEST_ID) == "skipped"
    ask.assert_not_awaited()
    repo.mark_request_category_failed.assert_not_awaited()
    repo.set_request_category.assert_not_awaited()


@pytest.mark.asyncio
async def test_empty_catalog_is_not_cached(monkeypatch):
    from app.services import procurement_categorizer as m

    rows_seq = [[], [{"id": 7, "name": "Освещение", "parent_id": None, "is_verified": True}]]
    get_all = AsyncMock(side_effect=rows_seq)
    monkeypatch.setattr(m, "CategoryRepository", lambda pool: MagicMock(get_all=get_all))
    cache = m.CategoryCatalogCache()
    assert (await cache.get(MagicMock()))[1] == frozenset()
    assert (await cache.get(MagicMock()))[1] == frozenset({7})
    get_all.assert_awaited_with(verified_only=False)


@pytest.mark.asyncio
async def test_failed_categorization_fires_on_failed_once_after_both_attempts(repo):
    hook = AsyncMock()
    ask = AsyncMock(return_value="0")
    c = RequestCategorizer(MagicMock(), repo, ask=ask, on_failed=hook)
    assert await c.categorize(REQUEST_ID) == "failed"
    assert ask.await_count == 2
    hook.assert_awaited_once_with(REQUEST_ID)


@pytest.mark.asyncio
async def test_crash_after_reading_fires_on_failed_with_request_id(repo):
    """Проход упал посреди работы: id заявки дочитывается, экран дизайнера перестаёт ждать."""
    hook = AsyncMock()
    ask = AsyncMock(side_effect=ValueError("boom"))
    assert await RequestCategorizer(MagicMock(), repo, ask=ask, on_failed=hook).categorize(REQUEST_ID) == "failed"
    hook.assert_awaited_once_with(REQUEST_ID)


@pytest.mark.asyncio
async def test_on_failed_not_fired_on_success_or_skip(repo):
    hook = AsyncMock()
    ok = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(return_value="260"), on_failed=hook)
    assert await ok.categorize(REQUEST_ID) == "ai"
    repo.get_request_for_categorization.return_value = None
    skipped = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(), on_failed=hook)
    assert await skipped.categorize(REQUEST_ID) == "skipped"
    hook.assert_not_awaited()


@pytest.mark.asyncio
async def test_failing_on_failed_hook_does_not_break_categorizer(repo):
    hook = AsyncMock(side_effect=RuntimeError("redis"))
    c = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(return_value="0"), on_failed=hook)
    assert await c.categorize(REQUEST_ID) == "failed"


@pytest.mark.asyncio
async def test_pass_that_lost_the_failed_write_is_silent(repo):
    repo.mark_request_category_failed.return_value = False
    hook = AsyncMock()
    c = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(return_value="0"), on_failed=hook)
    assert await c.categorize(REQUEST_ID) == "failed"
    hook.assert_not_awaited()


@pytest.mark.asyncio
async def test_unmarked_failure_is_not_final_and_stays_silent(repo):
    repo.get_request_for_categorization.side_effect = RuntimeError("db gone")
    repo.mark_request_category_failed.side_effect = RuntimeError("db still gone")
    hook = AsyncMock()
    c = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(), on_failed=hook)
    assert await c.categorize(REQUEST_ID) == "failed"
    hook.assert_not_awaited()


@pytest.mark.asyncio
async def test_schedule_runs_in_background(repo):
    c = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(return_value="260"))
    c.schedule(REQUEST_ID)
    for _ in range(50):
        if repo.set_request_category.await_count:
            break
        await asyncio.sleep(0.01)
    repo.set_request_category.assert_awaited_once_with(REQUEST_ID, 260, 1)


@pytest.mark.asyncio
async def test_catch_up_processes_pending_positions(repo):
    c = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(return_value="260"))
    assert await c.catch_up() == 1
    repo.list_pending_request_ids.assert_awaited_once_with(120)
    repo.set_request_category.assert_awaited_once_with(REQUEST_ID, 260, 1)
    # Без рассылки повторять нечего: список проектов не читается.
    repo.list_unnotified_request_ids.assert_not_awaited()


@pytest.mark.asyncio
async def test_catch_up_repeats_mailing_of_unnotified_projects(repo):
    repo.list_pending_request_ids.return_value = []
    repo.list_unnotified_request_ids.return_value = [8, 9]
    hook = AsyncMock(side_effect=[RuntimeError("mail"), 0])
    ask = AsyncMock()
    assert await RequestCategorizer(MagicMock(), repo, ask=ask, on_categorized=hook).catch_up(300) == 2
    assert [c.args for c in hook.await_args_list] == [(8,), (9,)]  # сбой первой не мешает второй
    ask.assert_not_awaited()
    repo.list_unnotified_request_ids.assert_awaited_once_with(300)


@pytest.mark.asyncio
async def test_catch_up_counts_positions_and_projects(repo):
    repo.list_pending_request_ids.return_value = [1, 2]
    repo.list_unnotified_request_ids.return_value = [8]
    hook = AsyncMock()
    c = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(return_value="260"), on_categorized=hook)
    assert await c.catch_up() == 3
    # Две позиции одного проекта и повтор рассылки: лишний вызов безвреден, рассылка сама держит захват.
    assert [c.args for c in hook.await_args_list] == [(1,), (2,), (8,)]


def test_attempt_limit_has_one_source():
    from app.models.procurement import MAX_CATEGORY_ATTEMPTS
    from app.services.procurement_categorizer import MAX_ATTEMPTS

    assert MAX_ATTEMPTS is MAX_CATEGORY_ATTEMPTS


def test_provisional_title_keeps_short_text_whole():
    assert provisional_title("Люстра в гостиную") == "Люстра в гостиную"


def test_provisional_title_takes_one_paragraph_and_flat_spaces():
    assert provisional_title("  Люстра   латунная\n\nещё подробности") == "Люстра латунная"


def test_provisional_title_cuts_on_a_word_boundary():
    text = "Люстра латунная на шесть плафонов для высокого потолка в большой гостиной"
    title = provisional_title(text)
    assert len(title) <= 60 and text.startswith(title) and text[len(title)] == " "


def test_provisional_title_cuts_a_single_long_word():
    assert provisional_title("я" * 100) == "я" * 60


@pytest.mark.parametrize(
    "answer,expected",
    [
        ("Люстра латунная", "Люстра латунная"),
        ("«Люстра латунная».", "Люстра латунная"),
        ('"Люстра".', "Люстра"),
        ("Люстра\nвторая строка", "Люстра"),
        ("  Люстра  ", "Люстра"),
        ("", None),
        ("  \n ", None),
        ("«»", None),
        ("12345", None),
        ("я" * 61, None),
        (None, None),
        ("Конечно! Вот название:", None),  # модель начинает со вступления, название на другой строке
        ("<text>Люстра</text>", None),
    ],
)
def test_clean_title(answer, expected):
    assert clean_title(answer) == expected


def _sellers(*pairs):
    return [{"category_id": c, "company_id": o} for c, o in pairs]


def test_options_paths_and_exclusions():
    options = {o.id: o for o in build_category_options(ROWS, [])}
    assert set(options) == {7, 260}
    assert options[260].path == "Освещение / Люстры и подвесные светильники"
    assert options[260].name == "Люстры и подвесные светильники" and options[260].companies_count == 0


def test_options_count_a_company_once_up_the_tree():
    rows = [*ROWS, {"id": 261, "name": "Бра", "parent_id": 7, "is_verified": True}]
    options = {o.id: o for o in build_category_options(rows, _sellers((260, 1), (261, 1), (261, 2)))}
    assert options[7].companies_count == 2  # поддерево, компания 1 один раз
    assert options[260].companies_count == 1 and options[261].companies_count == 2


def test_options_count_sellers_of_an_unverified_child():
    rows = [*ROWS, {"id": 262, "name": "Новое", "parent_id": 260, "is_verified": False}]
    options = {o.id: o for o in build_category_options(rows, _sellers((262, 1)))}
    assert 262 not in options and options[260].companies_count == 1  # формула видимости идёт и туда


def test_options_count_makers_through_a_link_up_and_down_the_target():
    """Связь «на заказ» (миграция 216): изготовитель считается в цели, её предках и потомках."""
    rows = [
        *ROWS,
        {"id": 6, "name": "Мебель", "parent_id": None, "is_verified": True},
        {"id": 372, "name": "Кресла", "parent_id": 6, "is_verified": True},
        {"id": 61, "name": "Кухонная мебель", "parent_id": 6, "is_verified": True},
        {"id": 11, "name": "Услуги для дома", "parent_id": None, "is_verified": True},
        {"id": 579, "name": "Мебель на заказ", "parent_id": 11, "is_verified": True},
        {"id": 494, "name": "Кухни на заказ", "parent_id": 11, "is_verified": True},
    ]
    links = [
        {"source_category_id": 579, "target_category_id": 6},
        {"source_category_id": 494, "target_category_id": 61},
    ]
    sellers = _sellers((579, 38), (494, 40), (372, 1))
    options = {o.id: o for o in build_category_options(rows, sellers, links)}
    assert options[372].companies_count == 2  # продавец кресел и изготовитель мебели на заказ
    assert options[61].companies_count == 2  # оба изготовителя
    assert options[6].companies_count == 3
    assert options[260].companies_count == 0  # на свет связь не распространяется
    without = {o.id: o for o in build_category_options(rows, sellers)}
    assert without[372].companies_count == 1 and without[61].companies_count == 0


@pytest.mark.asyncio
async def test_options_cache_lives_a_minute(monkeypatch):
    from app.services import procurement_categorizer as m

    get_all = AsyncMock(return_value=ROWS)
    sellers = AsyncMock(return_value=[])
    links = AsyncMock(return_value=[])
    monkeypatch.setattr(m, "CategoryRepository", lambda pool: MagicMock(get_all=get_all))
    monkeypatch.setattr(
        m,
        "ProcurementRepository",
        lambda pool: MagicMock(
            list_category_sellers=sellers,
            list_category_links=links,
            list_direction_sellers=AsyncMock(return_value=[]),
        ),
    )
    now = [100.0]
    monkeypatch.setattr(m.time, "monotonic", lambda: now[0])
    cache = m.CategoryOptionsCache()
    await cache.get(MagicMock())
    await cache.get(MagicMock())
    assert get_all.await_count == 1
    now[0] += 61
    await cache.get(MagicMock())
    assert get_all.await_count == 2 and sellers.await_count == 2
