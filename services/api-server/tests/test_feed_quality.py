"""Балл заполненности проекта: потолки, монотонность, сумма разбивки."""
import pytest

from app.models.feed import ProjectFacts
from app.services.feed.quality import QUALITY_VERSION, project_quality


def facts(**overrides) -> ProjectFacts:
    base = dict(description_len=0, image_count=0, attribute_count=0,
                technology_count=0, plan_count=0, product_count=0)
    base.update(overrides)
    return ProjectFacts(**base)


def test_empty_project_is_zero():
    result = project_quality(facts())
    assert result.score == 0
    assert result.version == QUALITY_VERSION
    assert set(result.breakdown) == {"description", "images", "attributes",
                                     "technologies", "plans", "products"}


def test_full_project_is_hundred():
    result = project_quality(facts(description_len=600, image_count=6, attribute_count=4,
                                   technology_count=1, plan_count=1, product_count=3))
    assert result.score == 100.0


def test_breakdown_sums_to_score():
    result = project_quality(facts(description_len=200, image_count=2, attribute_count=1,
                                   product_count=1))
    assert round(sum(result.breakdown.values()), 2) == result.score


@pytest.mark.parametrize("n, expected", [(0, 0), (49, 0), (50, 0), (600, 30), (5000, 30)])
def test_description_thresholds(n, expected):
    assert project_quality(facts(description_len=n)).breakdown["description"] == expected


def test_description_is_monotonic():
    points = [project_quality(facts(description_len=n)).breakdown["description"]
              for n in (50, 100, 200, 400, 600)]
    assert points == sorted(points)
    assert 0 < points[1] < points[3] < 30


@pytest.mark.parametrize("n, expected", [(0, 0), (1, 7), (2, 11), (3, 15), (4, 19), (5, 22), (6, 25), (50, 25)])
def test_image_points_are_capped(n, expected):
    assert project_quality(facts(image_count=n)).breakdown["images"] == expected


@pytest.mark.parametrize("n, expected", [(0, 0), (1, 5), (4, 20), (9, 20)])
def test_attribute_points(n, expected):
    assert project_quality(facts(attribute_count=n)).breakdown["attributes"] == expected


@pytest.mark.parametrize("n, expected", [(0, 0), (1, 4), (2, 7), (3, 10), (30, 10)])
def test_product_points(n, expected):
    assert project_quality(facts(product_count=n)).breakdown["products"] == expected


def test_technologies_and_plans_are_binary():
    assert project_quality(facts(technology_count=3)).breakdown["technologies"] == 10
    assert project_quality(facts(plan_count=7)).breakdown["plans"] == 5
