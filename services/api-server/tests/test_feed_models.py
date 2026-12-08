"""kind ↔ (type, is_idea) и форма ответа ленты."""
import pytest

from app.models.feed import FeedKind, FeedProjectItem, ProjectsFeedResponse, kind_filter, kind_from_row


@pytest.mark.parametrize("kind, expected", [
    (FeedKind.DESIGN, ("design_project", False)),
    (FeedKind.ARCHITECTURE, ("architectural_solution", False)),
    (FeedKind.LANDSCAPE, ("landscape_project", False)),
    (FeedKind.INTERIOR, (None, True)),
])
def test_kind_filter(kind, expected):
    assert kind_filter(kind) == expected


@pytest.mark.parametrize("row, expected", [
    ({"is_idea": True, "type": "design_project"}, FeedKind.INTERIOR),
    ({"is_idea": False, "type": "design_project"}, FeedKind.DESIGN),
    ({"is_idea": False, "type": "architectural_solution"}, FeedKind.ARCHITECTURE),
    ({"is_idea": False, "type": "landscape_project"}, FeedKind.LANDSCAPE),
])
def test_kind_from_row(row, expected):
    assert kind_from_row(row) == expected


def test_kind_from_row_unknown_type_falls_back_to_design():
    assert kind_from_row({"is_idea": False, "type": "something_new"}) == FeedKind.DESIGN


def test_response_shape():
    item = FeedProjectItem(
        id=1, kind=FeedKind.DESIGN, title="Т", description=None, images=[],
        author={"type": "platform", "id": None, "name": "Благоустрой", "avatar_url": None, "is_verified": True},
        attributes=[], product_count=0, share_code="iAbCdEf", share_url="https://erablaga.ru/i/iAbCdEf", position=0,
    )
    resp = ProjectsFeedResponse(feed_id="x-000000000000", algo="projects_v1", items=[item], next_cursor=None)
    data = resp.model_dump()
    assert data["items"][0]["kind"] == "design"
    assert data["next_cursor"] is None
