import pytest
from pydantic import ValidationError

from app.models.photo_generation import PhotoGenerationRequestCreate
from app.services.photo_prompt_products import (
    describe_product,
    format_room_dimensions,
    parse_number,
)

SURFACES = frozenset({572, 81})


def _facts(name, *, category_id=None, category_name=None, attributes=None):
    return {
        "name": name,
        "category_id": category_id,
        "category_name": category_name,
        "attributes": attributes or {},
    }


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("670", 670.0),
        ("1,06", 1.06),
        ("2 430", 2430.0),
        ("4 365", 4365.0),
        ("Ткань", None),
        ("0", None),
        (None, None),
    ],
)
def test_parse_number(raw, expected):
    assert parse_number(raw) == expected


def test_object_size_from_millimetre_columns():
    info = describe_product(
        _facts(
            "Пуф",
            category_id=40,
            category_name="Пуфы",
            attributes={88: ["670"], 89: ["670"], 780: ["850"], 53: ["Бежевый"], 967: ["Ткань"]},
        ),
        SURFACES,
    )
    assert info.description == (
        "[OBJECT] Пуфы «Пуф» (size: length 67 cm, width 67 cm, height 85 cm; "
        "colour: Бежевый; material: Ткань)"
    )
    assert info.has_size and not info.is_surface


def test_centimetre_columns_holding_millimetres_are_rescaled():
    # Так гарнитур и тумба лежат в каталоге: подпись «см», значения в мм.
    kitchen = describe_product(
        _facts("Кухня", attributes={1256: ["4 365"], 1253: ["600"], 1252: ["2 430"]}),
        SURFACES,
    )
    assert "width 436.5 cm, depth 60 cm, height 243 cm" in kitchen.description

    cabinet = describe_product(
        _facts("Тумба", attributes={1256: ["580"], 1253: ["460"], 1252: ["580"]}),
        SURFACES,
    )
    assert "width 58 cm, depth 46 cm, height 58 cm" in cabinet.description


def test_honest_centimetres_are_kept():
    sofa = describe_product(
        _facts("Диван", attributes={1256: ["320"], 1253: ["100"], 1252: ["90"]}),
        SURFACES,
    )
    assert "width 320 cm, depth 100 cm, height 90 cm" in sofa.description


def test_implausible_size_is_dropped_rather_than_guessed():
    info = describe_product(
        _facts("Шкаф", attributes={1256: ["9000"], 1253: ["60"], 1252: ["240"]}),
        SURFACES,
    )
    assert info.description == "[OBJECT] «Шкаф»"
    assert not info.has_size


def test_wallpaper_is_a_surface_with_roll_size():
    info = describe_product(
        _facts(
            "Обои Mojito",
            category_id=572,
            category_name="Рулонные обои",
            attributes={1105: ["1,06х10,05"]},
        ),
        SURFACES,
    )
    assert info.is_surface and info.has_size
    assert info.description == (
        "[SURFACE MATERIAL] Рулонные обои «Обои Mojito» "
        "(size: roll 1.06 m wide, 10.05 m long)"
    )


def test_tile_size_ignores_thickness():
    info = describe_product(
        _facts(
            "Плитка Picket",
            category_id=81,
            category_name="Плитка и керамогранит",
            attributes={88: ["75"], 89: ["300"], 780: ["10"], 967: ["Керамика"]},
        ),
        SURFACES,
    )
    assert "size: one piece 7.5 × 30 cm" in info.description
    assert "height" not in info.description


def test_product_without_attributes_is_name_only():
    info = describe_product(_facts("Штора"), SURFACES)
    assert info.description == "[OBJECT] «Штора»"
    assert not info.has_size


def test_format_room_dimensions():
    assert (
        format_room_dimensions(length_m=4.2, width_m=3.1, height_m=2.7)
        == "floor 4.2 × 3.1 m, ceiling height 2.7 m"
    )
    assert format_room_dimensions(length_m=None, width_m=None, height_m=2.5) == (
        "ceiling height 2.5 m"
    )
    assert format_room_dimensions(length_m=None, width_m=None, height_m=None) is None


def _redesign(**extra):
    return PhotoGenerationRequestCreate(
        mode="interior", room_id=1, style_id=1, idempotency_key="idem-key-1", **extra
    )


def test_room_dimensions_are_optional_and_accepted():
    data = _redesign(room_length_m=4.2, room_width_m=3.1, room_height_m=2.7)
    assert data.has_room_dimensions
    assert not _redesign().has_room_dimensions


def test_room_length_and_width_come_together():
    with pytest.raises(ValidationError):
        _redesign(room_length_m=4.2)


def test_room_dimensions_rejected_where_they_mean_nothing():
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(
            generation_type="text", prompt="Кухня", room_height_m=2.7,
            idempotency_key="idem-key-1",
        )
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(
            mode="architecture", building_type_id=1, style_id=8, room_height_m=2.7,
            idempotency_key="idem-key-1",
        )
