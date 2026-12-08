import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models import procurement as procurement_models
from app.models.notification_settings import (
    DEFAULT_ENABLED,
    EVENT_TITLES,
    EVENTS_BY_ROLE,
    NotificationEvent,
)
from app.models.procurement import (
    MAX_FILES_PER_PROJECT,
    MAX_OFFER_ITEMS,
    MAX_REQUESTS_PER_CALL,
    CategorySource,
    CompanyRequestListItem,
    FileOrder,
    OfferInput,
    OfferItemInput,
    ParseRequest,
    RequestInput,
    RequestResponse,
    RequestsAdd,
    RequestUpdate,
    ProjectCreate,
    ValueKind,
)
from app.utils.procurement_revisions import format_quantity

MIGRATION_204 = Path(__file__).resolve().parents[1] / "migrations" / "204_procurement.sql"
MIGRATION_215 = Path(__file__).resolve().parents[1] / "migrations" / "215_procurement_positions.sql"


def _item(**kw):
    return OfferItemInput(product_id=1, **kw)


def test_offer_discount_needs_both_fields():
    with pytest.raises(ValidationError, match="Скидка указана не полностью"):
        OfferInput(items=[_item(discount_kind=ValueKind.PERCENT)], manager_name="Анна", manager_phone="+7 900")


def test_offer_percent_above_99_rejected():
    with pytest.raises(ValidationError, match="Процент от 1 до 99"):
        OfferInput(
            items=[_item(discount_kind=ValueKind.PERCENT, discount_value=100)], manager_name="А", manager_phone="1"
        )


def test_offer_duplicate_products_rejected():
    with pytest.raises(ValidationError, match="Товар повторяется"):
        OfferInput(items=[_item(), _item()], manager_name="А", manager_phone="1")


def test_offer_answers_the_whole_project_up_to_forty_items():
    """Предложение одно на проект, а не на позицию: десяти товаров уже мало."""
    assert MAX_OFFER_ITEMS == 40
    items = [OfferItemInput(product_id=i) for i in range(1, MAX_OFFER_ITEMS + 2)]
    assert len(OfferInput(items=items[:MAX_OFFER_ITEMS], manager_name="А", manager_phone="1").items) == MAX_OFFER_ITEMS
    with pytest.raises(ValidationError):
        OfferInput(items=items, manager_name="А", manager_phone="1")


def test_offer_reward_needs_both_fields():
    with pytest.raises(ValidationError, match="Вознаграждение указано не полностью"):
        OfferInput(items=[_item()], manager_name="А", manager_phone="1", reward_kind=ValueKind.AMOUNT)


def test_offer_valid_with_discount_and_reward():
    offer = OfferInput(
        items=[_item(discount_kind=ValueKind.PERCENT, discount_value=10)],
        manager_name="А",
        manager_phone="1",
        reward_kind=ValueKind.AMOUNT,
        reward_value=500,
    )
    assert offer.items[0].discount_value == 10


def test_migration_204_declares_every_table_and_check():
    sql = MIGRATION_204.read_text(encoding="utf-8")
    for table in (
        "procurement_projects",
        "procurement_project_files",
        "procurement_requests",
        "procurement_offers",
        "procurement_offer_items",
        "notification_settings",
    ):
        assert f"CREATE TABLE IF NOT EXISTS mydb.{table}" in sql
    assert "CHECK (contact_mode IN ('designer', 'client'))" in sql
    assert "CHECK (category_source IN ('pending', 'ai', 'designer', 'failed'))" in sql
    assert "uq_procurement_offers_request_company" in sql
    assert "uq_procurement_offer_items_offer_product" in sql
    requests_table = re.search(r"CREATE TABLE IF NOT EXISTS mydb\.procurement_requests \((.*?)\n\);", sql, re.S)
    assert requests_table and "category_id" in requests_table.group(1)
    assert "REFERENCES mydb.categories" not in requests_table.group(1)
    assert "INSERT INTO mydb.notification_settings" in sql and "order_email_notifications = false" in sql


def test_migration_204_repeats_offer_input_rules():
    sql = re.sub(r"\s+", " ", MIGRATION_204.read_text(encoding="utf-8"))
    assert (
        "CONSTRAINT procurement_offers_reward_range CHECK ( "
        "reward_value >= 1 AND (reward_kind <> 'percent' OR reward_value <= 99) )"
    ) in sql
    assert (
        "CONSTRAINT procurement_offer_items_discount_range CHECK ( "
        "discount_value >= 1 AND (discount_kind <> 'percent' OR discount_value <= 99) )"
    ) in sql


def test_notification_defaults_cover_every_event():
    assert set(DEFAULT_ENABLED) == set(NotificationEvent)
    assert set(EVENT_TITLES) == set(NotificationEvent)
    assert DEFAULT_ENABLED[NotificationEvent.NEW_ORDER] is True
    # Комплектация тоже включена: без писем компания не узнаёт о заявках, дизайнер — об ответах.
    assert all(DEFAULT_ENABLED.values())
    listed = {e for events in EVENTS_BY_ROLE.values() for e in events}
    assert listed == set(NotificationEvent)


@pytest.mark.parametrize(
    "build",
    [
        lambda: OfferItemInput(product_id=2**31),
        lambda: OfferItemInput(product_id=1, discount_kind="amount", discount_value=2**31),
        lambda: ProjectCreate(city_id=1, requests=[{"text": "Диван", "category_id": 260}], budget_kopecks=2**63),
        lambda: ProjectCreate(city_id=0, requests=[{"text": "Диван", "category_id": 260}]),
        lambda: ProjectCreate(city_id=2**31, requests=[{"text": "Диван", "category_id": 260}]),
        lambda: RequestInput(text="Диван", category_id=2**31),
        lambda: RequestInput(text="Диван", category_id=0),
        lambda: RequestUpdate(category_id=2**31),
        lambda: FileOrder(file_ids=[2**31]),
    ],
)
def test_numbers_past_their_column_are_refused(build):
    with pytest.raises(ValidationError):
        build()


def test_project_needs_city_and_at_least_one_position_and_title_is_optional():
    assert ProjectCreate(city_id=1, requests=[{"text": "Люстра", "category_id": 260}]).title is None
    with pytest.raises(ValidationError):
        ProjectCreate(requests=[{"text": "Люстра", "category_id": 260}])
    with pytest.raises(ValidationError):
        ProjectCreate(city_id=1, title="Квартира")
    with pytest.raises(ValidationError):
        ProjectCreate(city_id=1, title="Квартира", requests=[])


@pytest.mark.parametrize("model", [ProjectCreate, RequestsAdd])
def test_positions_per_call_are_limited(model):
    extra = {"city_id": 1} if model is ProjectCreate else {}
    model(**extra, requests=[{"text": "Люстра", "category_id": 260}] * MAX_REQUESTS_PER_CALL)
    with pytest.raises(ValidationError):
        model(**extra, requests=[{"text": "Люстра", "category_id": 260}] * (MAX_REQUESTS_PER_CALL + 1))


def test_project_files_are_limited_and_default_to_none():
    file = {"url": "https://s3/procurement/a.webp", "kind": "image", "original_name": "a.jpg"}
    assert ProjectCreate(city_id=1, requests=[{"text": "Люстра", "category_id": 260}]).files == []
    ProjectCreate(city_id=1, requests=[{"text": "Люстра", "category_id": 260}], files=[file] * MAX_FILES_PER_PROJECT)
    with pytest.raises(ValidationError):
        ProjectCreate(
            city_id=1, requests=[{"text": "Люстра", "category_id": 260}], files=[file] * (MAX_FILES_PER_PROJECT + 1)
        )


def test_position_text_is_trimmed_before_the_length_check():
    assert RequestInput(text="  Люстра латунная ", category_id=260).text == "Люстра латунная"
    assert RequestInput(text=" " + "я" * 500 + " ", category_id=260).text == "я" * 500
    for bad in ("", "   ", "я" * 501):
        with pytest.raises(ValidationError):
            RequestInput(text=bad, category_id=260)
        with pytest.raises(ValidationError):
            RequestUpdate(text=bad)


def test_position_length_matches_migration_and_parser():
    from app.services.procurement_categorizer import MAX_POSITION_LENGTH

    sql = MIGRATION_215.read_text(encoding="utf-8")
    assert f"CHECK (char_length(text) BETWEEN 1 AND {MAX_POSITION_LENGTH})" in sql
    RequestInput(text="я" * MAX_POSITION_LENGTH, category_id=260)
    with pytest.raises(ValidationError):
        RequestInput(text="я" * (MAX_POSITION_LENGTH + 1), category_id=260)


@pytest.mark.parametrize("source", ["pending", "failed", "text"])
def test_client_cannot_name_a_machine_category_source(source):
    """`pending` и `failed` ставит только сервер: иначе позицию можно было бы спрятать от прохода."""
    with pytest.raises(ValidationError):
        RequestInput(text="Люстра", category_id=260, category_source=source)
    assert RequestInput(text="Люстра", category_id=260, category_source="ai").category_source == "ai"
    assert RequestInput(text="Люстра", category_id=260).category_source is None


def test_position_without_category_is_refused():
    """Позицию без категории не увидит ни одна компания: дизайнер выбирает категорию сам или убирает позицию."""
    with pytest.raises(ValidationError, match="Выберите категорию"):
        RequestInput(text="люстра")
    with pytest.raises(ValidationError, match="Выберите категорию"):
        ProjectCreate(city_id=1, requests=[{"text": "люстра"}])
    with pytest.raises(ValidationError, match="Выберите категорию"):
        RequestsAdd(requests=[{"text": "люстра", "category_id": None}])


def test_position_update_tells_unset_from_null():
    assert RequestUpdate().model_dump(exclude_unset=True) == {}
    assert RequestUpdate(closed=False).model_dump(exclude_unset=True) == {"closed": False}
    assert RequestUpdate(text=" Бра ").model_dump(exclude_unset=True) == {"text": "Бра"}


def test_parse_request_text_bounds():
    assert ParseRequest(text="  нужна люстра\nи два кресла ").text == "нужна люстра\nи два кресла"
    for bad in ("", "  \n ", "я" * 2001):
        with pytest.raises(ValidationError):
            ParseRequest(text=bad)


def test_migration_215_declares_positions_without_a_category_fk():
    sql = MIGRATION_215.read_text(encoding="utf-8")
    table = re.search(r"CREATE TABLE IF NOT EXISTS mydb\.procurement_positions \((.*?)\n\);", sql, re.S)
    assert table
    body = table.group(1)
    # Слияние категорий удаляет исходную: внешний ключ молча снял бы категорию с живых позиций.
    assert "category_id" in body and "REFERENCES mydb.categories" not in body
    assert "REFERENCES mydb.procurement_requests(id) ON DELETE CASCADE" in body
    listed = re.findall(r"'([^']+)'", re.search(r"category_source IN \(([^)]*)\)", body).group(1))
    assert sorted(listed) == sorted(source.value for source in CategorySource)
    flat = re.sub(r"\s+", " ", sql)
    assert (
        "ADD COLUMN IF NOT EXISTS position_id bigint REFERENCES mydb.procurement_positions(id) ON DELETE SET NULL"
    ) in flat
    assert "ADD COLUMN IF NOT EXISTS accepted_snapshot jsonb" in flat
    # Одна заявка на проект: на этом держится get_project_request.
    assert "UNIQUE INDEX IF NOT EXISTS uq_procurement_requests_project ON mydb.procurement_requests" in flat


@pytest.mark.parametrize(
    "value,unit,expected",
    [
        (Decimal("24"), "м²", "24 м²"),
        (Decimal("1.500"), "м", "1,5 м"),
        (Decimal("0.125"), "т", "0,125 т"),
        (Decimal("100.000"), "шт", "100 шт"),
        (Decimal("1E+3"), "пог. м", "1000 пог. м"),
    ],
)
def test_format_quantity(value, unit, expected):
    assert format_quantity(value, unit) == expected


def test_offer_terms_max_length():
    base = {"items": [{"product_id": 1}], "manager_name": "A", "manager_phone": "1"}
    OfferInput(**base, terms="x" * 1000)
    with pytest.raises(ValidationError):
        OfferInput(**base, terms="x" * 1001)


def test_percent_discount_max_99():
    base = {"manager_name": "A", "manager_phone": "1"}
    OfferInput(**base, items=[{"product_id": 1, "discount_kind": "percent", "discount_value": 99}])
    with pytest.raises(ValidationError):
        OfferInput(**base, items=[{"product_id": 1, "discount_kind": "percent", "discount_value": 100}])


def test_migrated_positions_do_not_look_freshly_edited():
    sql = re.sub(r"\s+", " ", MIGRATION_215.read_text(encoding="utf-8"))
    columns = re.search(r"INSERT INTO mydb\.procurement_positions \(([^)]*)\) VALUES", sql).group(1)
    assert "updated_at" in columns
