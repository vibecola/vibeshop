from scripts.migrate_urls_to_s3 import _COLUMNS_SQL, _would_overflow, build_replacement

BASE = "https://storage.yandexcloud.net/blagoustroymediadev"


def test_replaces_prefix_in_plain_string():
    assert build_replacement("/static/mediabucket/companies/logos/a.png", BASE) == \
        BASE + "/companies/logos/a.png"


def test_idempotent_on_already_migrated():
    already = BASE + "/companies/logos/a.png"
    assert build_replacement(already, BASE) == already


def test_replaces_inside_json_text():
    src = '{"image_url": "/static/mediabucket/products/x.jpg"}'
    assert build_replacement(src, BASE) == \
        '{"image_url": "' + BASE + '/products/x.jpg"}'


def test_columns_sql_excludes_generated_and_selects_limit():
    assert "c.is_generated = 'NEVER'" in _COLUMNS_SQL
    assert "character_maximum_length" in _COLUMNS_SQL


def test_would_overflow():
    old = "/static/mediabucket/"
    new = BASE + "/"
    # varchar(36) с уже почти полным значением переполнится
    assert _would_overflow(36, 36, old, new) is True
    # широкий лимит — не переполнится
    assert _would_overflow(36, 500, old, new) is False
    # нет лимита (text) — никогда
    assert _would_overflow(36, None, old, new) is False
    # обратная замена (new короче old) — никогда
    assert _would_overflow(500, 500, new, old) is False
