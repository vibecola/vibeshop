import pytest

from catalog_importer.services import image_failures


@pytest.mark.parametrize(
    ("error_text", "code"),
    [
        ("image download response must be an image", "not_an_image"),
        ("image download returned 404", "not_found"),
        ("image download returned 403", "forbidden"),
        ("image download exceeded size limit", "too_large"),
        ("image too large: 60000000 pixels", "too_large"),
        ("image URL host resolves to a blocked IP: 10.0.0.1", "bad_url"),
        ("image host could not be resolved: nope.example", "bad_url"),
        ("worker attempts limit exceeded", "unavailable"),
        ("image download returned 503", "unavailable"),
        ("что-то новое", "other"),
        (None, "other"),
    ],
)
def test_classify(error_text, code):
    assert image_failures.classify(error_text) == code


def test_summarize_merges_texts_by_code_and_caps_samples():
    groups = [
        {"error_text": "image download returned 404", "count": 1, "urls": ["https://x/1"]},
        {
            "error_text": "image download response must be an image",
            "count": 5,
            "urls": ["https://cloud/a", "https://cloud/b", "https://cloud/c"],
        },
        {"error_text": "image download returned 410", "count": 2, "urls": ["https://x/2", "https://x/1"]},
    ]
    result = image_failures.summarize(groups)
    assert [r["code"] for r in result] == ["not_an_image", "not_found"]
    assert result[0]["count"] == 5
    assert result[0]["reason"] == image_failures.REASONS["not_an_image"]
    assert result[1]["count"] == 3
    # Повторяющаяся ссылка не дублируется в примерах.
    assert result[1]["samples"] == ["https://x/1", "https://x/2"]


def test_summarize_empty():
    assert image_failures.summarize([]) == []
