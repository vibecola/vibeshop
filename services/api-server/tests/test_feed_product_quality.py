"""Заполненность карточки товара: сумма максимумов, шаги, пороги, примеры из спеки."""
import pytest

from app.models.feed_products import ProductFacts
from app.services.feed.product_quality import PRODUCT_QUALITY_VERSION, product_quality

FULL = ProductFacts(
    description_len=600, image_count=5, attribute_count=5, has_brand=True,
    about_len=300, equipment_len=40, warranty_len=40, extra_info_len=0, has_price=True,
)
EMPTY = ProductFacts(
    description_len=0, image_count=0, attribute_count=0, has_brand=False,
    about_len=0, equipment_len=0, warranty_len=0, extra_info_len=0, has_price=False,
)
# Карточка старого формата: только description, ни одного нового текстового поля.
LEGACY_FULL = ProductFacts(**{**EMPTY.__dict__, "description_len": 600, "image_count": 5,
                              "attribute_count": 5, "has_brand": True, "has_price": True})


def test_full_card_scores_exactly_hundred():
    result = product_quality(FULL)
    assert result.score == 100.0
    assert result.version == PRODUCT_QUALITY_VERSION
    assert sum(result.breakdown.values()) == 100.0


def test_version_is_bumped_for_the_new_text_rule():
    # Смена правила текста — новая версия: ночной проход перепишет все баллы.
    assert PRODUCT_QUALITY_VERSION == 2


def test_legacy_card_tops_out_at_ninety():
    """Старый формат не добирает блоки «О товаре», «Комплектация», «Гарантия»:
    сотня достижима только в новом."""
    assert product_quality(LEGACY_FULL).score == 90.0
    assert product_quality(LEGACY_FULL).breakdown["description"] == 30.0


@pytest.mark.parametrize("field", ["about_len", "equipment_len", "warranty_len", "extra_info_len"])
def test_any_new_text_field_hides_the_legacy_description(field):
    """Как в приложении (detail_blocks_mapper._buildDescriptionBlocks): если
    заполнено хоть одно новое поле, старое описание не выводится — и баллов за
    него нет. Даже если новое поле короткое."""
    facts = ProductFacts(**{**EMPTY.__dict__, "description_len": 600, field: 10})
    assert product_quality(facts).breakdown["description"] == 0.0


@pytest.mark.parametrize("about_len,low,high", [
    (40, 0.0, 0.0),       # порог: короче — не текст
    (110, 14.0, 16.0),    # средняя длина «О товаре» на проде
    (300, 30.0, 30.0),    # потолок
    (400, 30.0, 30.0),    # лимит поля — тот же потолок
])
def test_about_product_fills_the_description_slot_on_its_own_curve(about_len, low, high):
    facts = ProductFacts(**{**EMPTY.__dict__, "about_len": about_len, "description_len": 600})
    points = product_quality(facts).breakdown["description"]
    assert low <= points <= high


def test_empty_card_scores_zero():
    assert product_quality(EMPTY).score == 0.0


@pytest.mark.parametrize("n,expected", [(0, 0.0), (1, 12.0), (2, 20.0), (3, 25.0), (4, 28.0), (5, 30.0), (40, 30.0)])
def test_image_points_are_capped(n, expected):
    facts = ProductFacts(**{**EMPTY.__dict__, "image_count": n})
    assert product_quality(facts).breakdown["images"] == expected


def test_name_photo_price_card_is_far_below_a_filled_one():
    # Карточка из прайс-листа: одно фото, цена и характеристики, больше ничего.
    thin = ProductFacts(**{**EMPTY.__dict__, "image_count": 1, "attribute_count": 16, "has_price": True})
    assert product_quality(thin).score == 32.0
    # Она же без характеристик.
    thinner = ProductFacts(**{**thin.__dict__, "attribute_count": 0})
    assert product_quality(thinner).score == 17.0


def test_attributes_are_capped_at_five():
    few = ProductFacts(**{**EMPTY.__dict__, "attribute_count": 3})
    many = ProductFacts(**{**EMPTY.__dict__, "attribute_count": 50})
    assert few.attribute_count < many.attribute_count
    assert product_quality(few).breakdown["attributes"] == 9.0
    assert product_quality(many).breakdown["attributes"] == 15.0


def test_short_description_earns_nothing_and_average_one_earns_most():
    short = ProductFacts(**{**EMPTY.__dict__, "description_len": 50})
    average = ProductFacts(**{**EMPTY.__dict__, "description_len": 397})
    assert product_quality(short).breakdown["description"] == 0.0
    # Средняя длина описания на проде — 397 символов: это большая часть 30 баллов.
    assert 24.0 < product_quality(average).breakdown["description"] < 26.0


@pytest.mark.parametrize("length", [600, 601, 5_000, 1_000_000])
def test_description_points_stop_at_the_ceiling_however_long_the_text(length):
    """Описание длиннее 600 символов стоит те же 30 баллов: простыня текста не
    должна вытягивать пустую карточку наверх ленты."""
    only_text = product_quality(ProductFacts(**{**EMPTY.__dict__, "description_len": length}))
    assert only_text.breakdown["description"] == 30.0
    assert only_text.score == 30.0
    # И у заполненной до предела карточки сумма не выходит за 100.
    everything = ProductFacts(
        description_len=length, image_count=1_000, attribute_count=1_000, has_brand=True,
        about_len=length, equipment_len=length, warranty_len=length, extra_info_len=length, has_price=True,
    )
    assert product_quality(everything).score == 100.0


@pytest.mark.parametrize("field,points", [("about_len", 4.0), ("equipment_len", 3.0), ("warranty_len", 3.0)])
def test_text_blocks_need_forty_characters(field, points):
    below = ProductFacts(**{**EMPTY.__dict__, field: 39})
    at = ProductFacts(**{**EMPTY.__dict__, field: 40})
    key = field.removesuffix("_len")
    assert product_quality(below).breakdown[key] == 0.0
    assert product_quality(at).breakdown[key] == points
