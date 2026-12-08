import pytest
from pydantic import ValidationError

from app.models.photo_generation import (
    Box,
    PhotoGenerationRequestCreate,
    Placement,
    PromptTemplateCreateRequest,
    PromptTemplateUpdateRequest,
)

KEY = "idem-key-123456"


def _placement(pid=101):
    return Placement(product_id=pid, box=Box(x=0.1, y=0.1, w=0.2, h=0.2))


def test_redesign_interior_valid():
    m = PhotoGenerationRequestCreate(
        generation_type="redesign", mode="interior", room_id=1,
        style_id=5, idempotency_key=KEY,
    )
    assert m.generation_type == "redesign"


def test_redesign_requires_style():
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(
            generation_type="redesign", mode="interior", room_id=1,
            idempotency_key=KEY,
        )


def test_redesign_rejects_placements():
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(
            generation_type="redesign", mode="interior", room_id=1, style_id=5,
            placements=[_placement()], idempotency_key=KEY,
        )


def test_tryon_valid():
    m = PhotoGenerationRequestCreate(
        generation_type="tryon", placements=[_placement(), _placement(101)],
        idempotency_key=KEY,
    )
    assert len(m.placements) == 2


def test_tryon_requires_placements():
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(generation_type="tryon", idempotency_key=KEY)


def test_tryon_rejects_mode_and_prompt():
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(
            generation_type="tryon", placements=[_placement()],
            mode="interior", idempotency_key=KEY,
        )
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(
            generation_type="tryon", placements=[_placement()],
            prompt="hi", idempotency_key=KEY,
        )


def test_text_requires_prompt():
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(generation_type="text", idempotency_key=KEY)


def test_text_valid_with_optional_products():
    m = PhotoGenerationRequestCreate(
        generation_type="text", prompt="нарисуй гостиную",
        product_ids=[1, 2], idempotency_key=KEY,
    )
    assert m.product_ids == [1, 2]


def test_placements_limit_is_ten():
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(
            generation_type="tryon",
            placements=[_placement() for _ in range(11)],
            idempotency_key=KEY,
        )


def _placement_of(product_id: int):
    return Placement(product_id=product_id, box=Box(x=0.1, y=0.1, w=0.2, h=0.2))


def test_tryon_allows_ten_frames_of_eight_products():
    # Две картинки комнаты + 8 товаров = 10; повтор товара картинки не добавляет.
    m = PhotoGenerationRequestCreate(
        generation_type="tryon",
        placements=[_placement_of(i % 8 + 1) for i in range(10)],
        idempotency_key=KEY,
    )
    assert len(m.placements) == 10


def test_tryon_rejects_nine_different_products():
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(
            generation_type="tryon",
            placements=[_placement_of(i) for i in range(1, 10)],
            idempotency_key=KEY,
        )


def test_redesign_allows_nine_products_and_rejects_ten():
    common = dict(
        generation_type="redesign", mode="interior", room_id=1, style_id=1,
        idempotency_key=KEY,
    )
    assert PhotoGenerationRequestCreate(product_ids=list(range(1, 10)), **common)
    # Повторы id — один товар, одна картинка.
    assert PhotoGenerationRequestCreate(product_ids=[1] * 12, **common)
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(product_ids=list(range(1, 11)), **common)


def test_text_rejects_ten_products():
    with pytest.raises(ValidationError):
        PhotoGenerationRequestCreate(
            generation_type="text", prompt="гостиная",
            product_ids=list(range(1, 11)), idempotency_key=KEY,
        )


def test_box_accepts_valid_normalized_coords():
    box = Box(x=0.1, y=0.2, w=0.3, h=0.4)
    assert box.w == 0.3


def test_box_rejects_out_of_bounds():
    with pytest.raises(ValidationError):
        Box(x=0.8, y=0.1, w=0.5, h=0.1)  # x + w = 1.3 > 1


def test_box_rejects_zero_size():
    with pytest.raises(ValidationError):
        Box(x=0.1, y=0.1, w=0.0, h=0.1)


def test_placement_requires_product_and_box():
    pl = Placement(product_id=101, box=Box(x=0.1, y=0.1, w=0.2, h=0.2))
    assert pl.product_id == 101


def test_prompt_template_interior_valid():
    m = PromptTemplateCreateRequest(
        scope="interior", room_id=1, style_id=5, prompt="Render {products}",
    )
    assert m.room_id == 1


def test_prompt_template_interior_rejects_building_type():
    with pytest.raises(ValidationError):
        PromptTemplateCreateRequest(
            scope="interior", room_id=1, building_type_id=2, style_id=5,
            prompt="x",
        )


def test_prompt_template_interior_requires_room():
    with pytest.raises(ValidationError):
        PromptTemplateCreateRequest(scope="interior", style_id=5, prompt="x")


def test_prompt_template_architecture_valid():
    m = PromptTemplateCreateRequest(
        scope="architecture", building_type_id=2, style_id=7, prompt="x",
    )
    assert m.building_type_id == 2


def test_prompt_template_architecture_rejects_room():
    with pytest.raises(ValidationError):
        PromptTemplateCreateRequest(
            scope="architecture", building_type_id=2, room_id=1, style_id=7,
            prompt="x",
        )


def test_prompt_template_rejects_blank_prompt():
    with pytest.raises(ValidationError):
        PromptTemplateCreateRequest(scope="interior", room_id=1, style_id=5, prompt="   ")


def test_prompt_template_update_partial():
    m = PromptTemplateUpdateRequest(prompt="new {products}")
    assert m.is_active is None
