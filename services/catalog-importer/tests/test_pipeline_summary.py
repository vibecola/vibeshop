from catalog_importer.importers.xlsx.product_row import ParseIssue
from catalog_importer.workers.pipeline.summary import (
    build_apply_summary,
    build_parse_failure_summary,
    build_validate_summary,
)


def test_validate_summary_aggregates_inputs() -> None:
    upsert_results = {
        "A-1": {"status": "ok"},
        "A-2": {"status": "error", "errors": ["sku занят"]},
    }
    category_issues = [{"raw": "Краска", "norm": "краска", "count": 1}]

    summary = build_validate_summary(
        total_rows=3,
        parsed_rows=2,
        parse_errors=["row 5: пустой sku"],
        upsert_results=upsert_results,
        category_issues=category_issues,
        skipped_pending_category=1,
        no_category=0,
    )

    # Ожидающие категории (pending) НЕ входят в error_count:
    # 1 parse_error + 1 prod_issue (A-2) = 2
    assert summary["error_count"] == 2
    assert summary["total_rows"] == 3
    assert summary["parsed_rows"] == 2
    assert summary["parse_errors"] == ["row 5: пустой sku"]
    assert summary["category_issues"] == category_issues
    assert summary["skipped_pending_category"] == 1
    assert summary["no_category"] == 0
    assert len(summary["product_issues"]) == 1
    assert summary["product_issues"][0]["sku"] == "A-2"
    assert summary["created"] == 1
    assert summary["updated"] == 0


def test_validate_summary_error_count_excludes_pending_and_no_category() -> None:
    summary = build_validate_summary(
        total_rows=5,
        parsed_rows=5,
        parse_errors=["row 2: bad"],
        upsert_results={
            "A-1": {"status": "ok"},
            "A-2": {"status": "error", "errors": ["boom"]},
        },
        category_issues=[
            {"raw": "Краска", "norm": "краска", "count": 3},
            {"raw": "Обои", "norm": "обои", "count": 2},
        ],
        skipped_pending_category=5,
        no_category=4,
    )

    # 1 parse_error + 1 prod_issue = 2 — pending (5) и no_category (4) не считаются.
    assert summary["error_count"] == 2
    assert summary["skipped_pending_category"] == 5
    assert summary["no_category"] == 4


def test_a_warning_is_not_counted_as_a_product_that_did_not_load() -> None:
    """Предупреждение оставляет товар в каталоге, значит это не отказ.

    `priceold` не число и обрезанный путь категории товар не роняют: он
    записан, просто без старой цены или с укороченной категорией. Считая их в
    `error_count`, экран печатал «2 товара не загрузились» под каталогом, где
    не загрузился один, а сравнение `error_count >= total_rows` (провал всего
    импорта) сдвигалось в сторону провала.
    """
    summary = build_validate_summary(
        total_rows=3,
        parsed_rows=2,
        parse_errors=[
            ParseIssue(code="price_missing", subject="Товар 1", text="цена пуста"),
            ParseIssue(
                code="value_invalid",
                subject="Товар 2",
                text="priceold не число",
                blocking=False,
            ),
            ParseIssue(
                code="category_path_truncated",
                subject="Категория 3",
                text="путь обрезан",
                blocking=False,
            ),
        ],
        upsert_results={"A-1": {"status": "ok"}},
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
    )

    assert summary["error_count"] == 1
    assert summary["warning_count"] == 2
    # Все три остаются видимыми: предупреждение не ошибка, но и не молчание.
    assert len(summary["parse_issues"]) == 3
    assert [issue["blocking"] for issue in summary["parse_issues"]] == [True, False, False]


def test_a_row_that_only_warned_is_not_counted_twice() -> None:
    """Строка с предупреждением лежит и в `rows`, и в `parse_errors`.

    Складывая их, `total_rows` считал её дважды, и «прочитано 2 из 3» врало на
    каждом фиде, где хоть у одного товара кривой `priceold`.
    """
    summary = build_validate_summary(
        total_rows=2,
        parsed_rows=2,
        parse_errors=[
            ParseIssue(
                code="value_invalid",
                subject="Товар 2",
                text="priceold не число",
                blocking=False,
            )
        ],
        upsert_results={"A-1": {"status": "ok"}, "A-2": {"status": "ok"}},
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
    )

    assert summary["error_count"] == 0
    assert summary["warning_count"] == 1


def test_validate_summary_counts_existing_skus_as_updates() -> None:
    summary = build_validate_summary(
        total_rows=3,
        parsed_rows=3,
        parse_errors=[],
        upsert_results={
            "A-1": {"status": "ok"},
            "A-2": {"status": "will_draft_pending_category"},
            "A-3": {"status": "error", "errors": ["bad sku"]},
        },
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
        existing_skus={"A-2", "A-3"},
    )

    assert summary["created"] == 1
    assert summary["updated"] == 1


def test_apply_summary_counts_created_and_updated() -> None:
    upsert_results = {
        "A-1": {"status": "created"},
        "A-2": {"status": "updated"},
        "A-3": {"status": "error", "errors": ["validation failed"]},
    }

    summary = build_apply_summary(
        total_rows=3,
        parsed_rows=3,
        parse_errors=[],
        upsert_results=upsert_results,
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
    )

    assert summary["created"] == 1
    assert summary["updated"] == 1
    # 0 parse_errors + 1 prod_issue (A-3)
    assert summary["error_count"] == 1


def test_apply_summary_pending_not_in_error_count() -> None:
    summary = build_apply_summary(
        total_rows=4,
        parsed_rows=4,
        parse_errors=[],
        upsert_results={"A-1": {"status": "created"}},
        category_issues=[{"raw": "Обои", "norm": "обои", "count": 3}],
        skipped_pending_category=3,
        no_category=0,
    )

    assert summary["error_count"] == 0
    assert summary["skipped_pending_category"] == 3
    assert summary["category_issues"] == [{"raw": "Обои", "norm": "обои", "count": 3}]


def test_validate_summary_assembles_preview_from_counts_and_deletable() -> None:
    summary = build_validate_summary(
        total_rows=3,
        parsed_rows=3,
        parse_errors=[],
        upsert_results={
            "A-1": {"status": "ok"},
            "A-2": {"status": "ok"},
            "A-3": {"status": "ok"},
        },
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
        existing_skus={"A-3"},
        deletable_count=7,
    )

    assert summary["created"] == 2
    assert summary["updated"] == 1
    assert summary["preview"] == {"new": 2, "update": 1, "delete": 7}


def test_validate_summary_preview_defaults_delete_to_zero() -> None:
    summary = build_validate_summary(
        total_rows=1,
        parsed_rows=1,
        parse_errors=[],
        upsert_results={"A-1": {"status": "ok"}},
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
    )

    assert summary["preview"] == {"new": 1, "update": 0, "delete": 0}


# --- Коды причин (NEC-548) -------------------------------------------------


def test_summary_renders_issues_as_lines_and_keeps_their_codes() -> None:
    """`parse_errors` обязаны остаться списком строк: их читают оба фронта.

    `db-load.js` и `lib/catalog-import.ts` берут `stats.parse_errors` как
    `string[]` и печатают как есть. Код едет рядом, в `parse_reasons`, где у
    объекта уже есть форма и добавить поле безопасно.
    """
    summary = build_validate_summary(
        total_rows=3,
        parsed_rows=1,
        parse_errors=[
            ParseIssue(code="price_missing", subject="Товар 1", text="цена — цена пуста"),
            ParseIssue(code="price_missing", subject="Товар 2", text="вариант 7 без цены"),
        ],
        upsert_results={},
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
    )

    assert summary["parse_errors"] == [
        "Товар 1: цена — цена пуста",
        "Товар 2: вариант 7 без цены",
    ]
    [reason] = summary["parse_reasons"]
    assert reason["code"] == "price_missing"
    assert reason["count"] == 2
    assert summary["error_count"] == 2


def _issues(*pairs: tuple[str, str, str]) -> list[ParseIssue]:
    return [
        ParseIssue(code=code, subject=subject, text=text)
        for code, subject, text in pairs
    ]


def test_summary_keeps_every_reason_not_just_the_top_two() -> None:
    """Предел в две причины — размер плашки в карточке, а не свойство отчёта.

    Экран разбора ошибок показывает их все, и обрезать список на сервере
    значит спрятать третью беду от единственного, кто может её починить.
    """
    summary = build_validate_summary(
        total_rows=4,
        parsed_rows=0,
        parse_errors=_issues(
            ("price_missing", "Товар A-1", "нет цены"),
            ("price_missing", "Товар A-2", "нет цены"),
            ("name_missing", "Товар A-3", "нет названия"),
            ("sku_missing", "Товар A-4", "нет артикула"),
        ),
        upsert_results={},
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
    )

    codes = [reason["code"] for reason in summary["parse_reasons"]]
    assert codes == ["price_missing", "name_missing", "sku_missing"]


def test_summary_carries_every_row_with_its_code_and_subject() -> None:
    """Разбор причины требует не числа, а списка: КАКИЕ именно товары.

    `parse_errors` для этого не годится: там строки, и код в них потерян.
    Группировка по тексту делит один код надвое, стоит парсеру сформулировать
    беду для товара и для варианта разными словами.
    """
    summary = build_validate_summary(
        total_rows=2,
        parsed_rows=0,
        parse_errors=_issues(
            ("price_missing", "Товар A-1", "нет цены"),
            ("price_missing", "Вариант 7 товара A-2", "у варианта нет цены"),
        ),
        upsert_results={},
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
    )

    assert summary["parse_issues"] == [
        {
            "code": "price_missing",
            "subject": "Товар A-1",
            "text": "нет цены",
            "sku": "",
            "name": "",
            "blocking": True,
        },
        {
            "code": "price_missing",
            "subject": "Вариант 7 товара A-2",
            "text": "у варианта нет цены",
            "sku": "",
            "name": "",
            "blocking": True,
        },
    ]
    assert summary["parse_issues_truncated"] is False


def test_a_catalog_broken_wholesale_does_not_get_written_to_the_database() -> None:
    """Список строк ограничен, и обрезание видно.

    Пятьдесят тысяч сломанных строк — это мегабайты jsonb в `jobs.stats` на
    каждую попытку синхронизации. Показывать столько всё равно нечего: за
    первой сотней человек уходит чинить выгрузку, а не листать.
    """
    many = _issues(*[("price_missing", f"Товар {i}", "нет цены") for i in range(3000)])
    summary = build_validate_summary(
        total_rows=3000,
        parsed_rows=0,
        parse_errors=many,
        upsert_results={},
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
    )

    assert len(summary["parse_issues"]) == 1000
    assert summary["parse_issues_truncated"] is True
    # Число при этом настоящее: обрезан список, а не счётчик.
    assert summary["parse_reasons"][0]["count"] == 3000
    assert summary["error_count"] == 3000


def test_legacy_strings_still_land_in_the_row_list() -> None:
    """Задача, разобранная до появления кодов, не исчезает из отчёта."""
    summary = build_validate_summary(
        total_rows=1,
        parsed_rows=0,
        parse_errors=["Товар A-9: цена пуста"],
        upsert_results={},
        category_issues=[],
        skipped_pending_category=0,
        no_category=0,
    )

    assert summary["parse_issues"] == [
        {
            "code": "unknown",
            "subject": "Товар A-9",
            "text": "цена пуста",
            "sku": "",
            "name": "",
            # Строка без кода — отказ: раньше других и не было.
            "blocking": True,
        }
    ]


def test_a_feed_that_parsed_nothing_gets_the_same_report() -> None:
    """Ветка «не разобралась ни одна строка» — самая важная для разбора.

    Она собирала свой словарь отдельно, мимо `_base`, и потому не получала ни
    полного списка причин, ни построчных объектов: экран разбора на самом
    тяжёлом случае оставался бы пустым.
    """
    summary = build_parse_failure_summary(
        parse_errors=_issues(
            ("price_missing", "Товар A-1", "нет цены"),
            ("name_missing", "Товар A-2", "нет названия"),
            ("sku_missing", "Товар A-3", "нет артикула"),
        )
    )

    assert summary["total_rows"] == 3
    assert summary["parsed_rows"] == 0
    assert summary["error_count"] == 3
    assert [reason["code"] for reason in summary["parse_reasons"]] == [
        "price_missing",
        "name_missing",
        "sku_missing",
    ]
    assert [row["subject"] for row in summary["parse_issues"]] == [
        "Товар A-1",
        "Товар A-2",
        "Товар A-3",
    ]



# ── черновики и изменённые ──────────────────────────────────────────────────


def _draft_row(sku, *, publish=True, photos=()):
    from decimal import Decimal

    from catalog_importer.importers.xlsx import ProductRow

    return ProductRow(
        row_number=2, sku=sku, name=sku, price=Decimal("1"), old_price=None,
        quantity=None, unit=None, group_key=None, category_source="Диван",
        brand=None, image_urls=tuple(photos), about_product=None, equipment=None,
        warranty=None, extra_info=None, description=None, is_custom=False,
        is_published=publish, characteristics=(),
    )


def test_count_drafts_after_apply_uses_the_publication_state():
    from catalog_importer.workers.pipeline.summary import count_drafts

    sent = [
        # Новый, без фото — черновик, категория ещё не выбрана.
        (_draft_row("A"), None, "диван"),
        # Существующий неопубликованный без фото, с категорией.
        (_draft_row("B"), 5, "диван"),
        # «Опубликовать: нет».
        (_draft_row("C", publish=False, photos=("u",)), 5, "диван"),
        # С фото — решат фото, не считается.
        (_draft_row("D", photos=("u",)), 5, "диван"),
        # Уже опубликован — не черновик, хоть фото в файле и нет.
        (_draft_row("E"), 5, "диван"),
        # api-server старой версии: про существующий не знаем.
        (_draft_row("F"), 5, "диван"),
        # Отказ — товара нет.
        (_draft_row("G"), 5, "диван"),
    ]
    results = {
        "A": {"status": "created", "published": False},
        "B": {"status": "updated", "published": False},
        "C": {"status": "created", "published": False},
        "D": {"status": "created", "published": False},
        "E": {"status": "updated", "published": True},
        "F": {"status": "updated"},
        "G": {"status": "error"},
    }

    assert count_drafts(sent, results) == {
        "no_photos": 2, "publish_off": 1, "categorized": 2,
    }


def test_count_drafts_before_apply_counts_new_products_only():
    from catalog_importer.workers.pipeline.summary import count_drafts

    sent = [(_draft_row("NEW"), None, "диван"), (_draft_row("OLD"), 5, "диван")]
    results = {"NEW": {"status": "ok"}, "OLD": {"status": "ok"}}

    assert count_drafts(sent, results, new_skus={"NEW"}) == {
        "no_photos": 1, "publish_off": 0, "categorized": 0,
    }


def test_count_changed_skips_untouched_products():
    from catalog_importer.workers.pipeline.summary import count_changed

    assert count_changed({
        "A": {"status": "updated", "changed": False},
        "B": {"status": "updated", "changed": True},
        "C": {"status": "updated"},
        "D": {"status": "created", "changed": True},
    }) == 2
