import pytest

from catalog_importer.services.feed_url import (
    FeedUrlError,
    detect_importer_slug,
    normalize_feed_url,
    validate_feed_url,
)

_TILDA_URL = (
    "https://store.tildaapi.com/api/getproductslist/"
    "?storepartuid=752185933893&recid=2442465891&getoptions=true&slice=1&size=40"
)
_DRIVE_URL = (
    "https://drive.google.com/drive/folders/"
    "1qc__cAUVg3aBRksePAY8LiWIIbrjHoDk?usp=drive_link"
)


@pytest.mark.parametrize(
    "url",
    [
        _TILDA_URL,
        "http://store.tildaapi.com/api/getproductslist/?storepartuid=1&recid=2",
        "https://tildaapi.com/api/getproductslist/?storepartuid=1&recid=2",
    ],
)
def test_detects_tilda(url):
    assert detect_importer_slug(url) == "tilda"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/feed.yml",
        "https://shop.ru/export/yandex.xml?token=abc",
        # чужой домен, лишь похожий на тильдовский — суффикс проверяется по точке
        "https://tildaapi.com.evil.ru/feed.xml",
    ],
)
def test_defaults_to_yml(url):
    assert detect_importer_slug(url) == "yml"


def test_tilda_path_on_other_host_is_tilda():
    url = "https://store.example.com/api/getproductslist/?storepartuid=1&recid=2"
    assert detect_importer_slug(url) == "tilda"


def test_detects_apphome_commerceml_google_drive_folder():
    assert detect_importer_slug(_DRIVE_URL) == "apphome_commerceml"


def test_validate_apphome_commerceml_requires_folder_link():
    validate_feed_url(_DRIVE_URL, "apphome_commerceml")
    with pytest.raises(FeedUrlError, match="id папки"):
        validate_feed_url(
            "https://drive.google.com/file/d/abc/view",
            "apphome_commerceml",
        )


def test_validate_accepts_full_tilda_url():
    validate_feed_url(_TILDA_URL, "tilda")


@pytest.mark.parametrize(
    "url",
    [
        "https://store.tildaapi.com/api/getproductslist/?recid=2442465891",
        "https://store.tildaapi.com/api/getproductslist/?storepartuid=752185933893",
        "https://store.tildaapi.com/api/getproductslist/",
    ],
)
def test_validate_rejects_incomplete_tilda_url(url):
    with pytest.raises(FeedUrlError):
        validate_feed_url(url, "tilda")


def test_validate_ignores_non_tilda():
    validate_feed_url("https://example.com/feed.yml", "yml")


# --- Нормализация: без неё UNIQUE (company_id, url) ловит только побайтовые дубли


def test_tilda_cache_buster_and_paging_collapse_to_one_url():
    """Главный кейс: ссылку из devtools скопировали дважды. В ней есть `c` —
    таймстамп, поэтому строки разные, а раздел магазина один и тот же."""
    first = normalize_feed_url(
        "https://store.tildaapi.com/api/getproductslist/"
        "?storepartuid=389591337112&recid=1261423021&c=1786180912466"
        "&getparts=true&getoptions=true&slice=1&size=36&flag_root=withroot",
        "tilda",
    )
    second = normalize_feed_url(
        "https://store.tildaapi.com/api/getproductslist/"
        "?recid=1261423021&storepartuid=389591337112&flag_root=withroot&c=999&size=100",
        "tilda",
    )
    assert first == second
    assert "c=" not in first and "slice=" not in first and "size=" not in first
    assert "storepartuid=389591337112" in first


def test_normalize_keeps_path_untouched():
    """Без завершающего слэша Tilda отвечает 301 — путь трогать нельзя."""
    url = "https://store.tildaapi.com/api/getproductslist/?storepartuid=1&recid=2"
    assert "/api/getproductslist/?" in normalize_feed_url(url, "tilda")


def test_normalize_lowercases_host_and_drops_fragment():
    normalized = normalize_feed_url(" HTTPS://Example.COM/feed.yml?b=2&a=1#frag ", "yml")
    # query у не-Tilda не пересобираем: порядок сохраняется
    assert normalized == "https://example.com/feed.yml?b=2&a=1"


def test_normalize_keeps_userinfo_case():
    """netloc.lower() ломал бы basic-auth: пароль регистрозависимый."""
    url = "https://Acme:PaSsW0rd@Feeds.X.ru/out.yml"
    assert normalize_feed_url(url, "yml") == "https://Acme:PaSsW0rd@feeds.x.ru/out.yml"


def test_normalize_does_not_reencode_foreign_query():
    """parse_qsl→urlencode перекодировал бы подпись, и провайдер ответил бы 403."""
    url = "https://feeds.x.ru/out.yml?sig=aB+cD/eF==&ts=1"
    assert normalize_feed_url(url, "yml") == url


def test_normalize_keeps_port():
    url = "https://feeds.x.ru:8443/out.yml?a=1"
    assert normalize_feed_url(url, "yml") == url


def test_normalize_keeps_yml_params_intact():
    """У YML нет волатильных параметров: ни токен, ни size выкидывать нельзя —
    чистка size/slice касается только Tilda, где их проставляет фетчер."""
    url = "https://supplier.test/export.yml?token=secret&size=40"
    assert normalize_feed_url(url, "yml") == url


def test_normalize_keeps_unknown_tilda_params():
    """Список волатильных параметров чёрный: неизвестное оставляем."""
    url = "https://store.tildaapi.com/api/getproductslist/?storepartuid=1&recid=2&custom=x"
    assert "custom=x" in normalize_feed_url(url, "tilda")


def test_normalize_drive_folder_drops_sharing_noise():
    assert normalize_feed_url(_DRIVE_URL, "apphome_commerceml") == (
        "https://drive.google.com/drive/folders/1qc__cAUVg3aBRksePAY8LiWIIbrjHoDk"
    )


# ─────────────────────────────────────────────────────────
# Семейство Tilda: покомпанийный форк ведёт себя как tilda везде,
# кроме собственно разбора ответа.
# ─────────────────────────────────────────────────────────


def test_company_fork_normalized_like_tilda():
    """Иначе UNIQUE (company_id, url) перестанет ловить дубли: одна и та же
    ссылка, скопированная из devtools дважды, отличается кэш-бастером `c`."""
    assert normalize_feed_url(_TILDA_URL, "sonandsova") == normalize_feed_url(
        _TILDA_URL, "tilda"
    )


def test_company_fork_validated_like_tilda():
    """Без storepartuid API отвечает `Wrong storepartuid` — ловим на создании,
    а не статусом failed через час."""
    with pytest.raises(FeedUrlError):
        validate_feed_url(
            "https://store.tildaapi.com/api/getproductslist/?recid=2442465891",
            "sonandsova",
        )


def test_company_fork_uses_tilda_fetcher():
    """Качалка выбирается по вхождению в семейство. С generic-фетчером Tilda
    отдаёт `parts: null`, и все товары уезжают в no_category."""
    from catalog_importer.services.feed_url import TILDA_FAMILY_SLUGS

    assert {"tilda", "sonandsova"} <= TILDA_FAMILY_SLUGS
    assert "yml" not in TILDA_FAMILY_SLUGS


def test_autodetect_never_guesses_a_company_fork():
    """Форк назначается явно (company_importer_access), а не угадывается по
    домену — иначе его получил бы каждый магазин на Tilda."""
    assert detect_importer_slug(_TILDA_URL) == "tilda"


# ── Соседние файлы выгрузки (Transistor) ──────────────────────────────────


def test_companion_url_replaces_the_last_path_segment():
    from catalog_importer.services.feed_url import companion_url

    assert (
        companion_url(
            "https://assets.transistor.ru/catalog/v3/sites/products.xml", "groups.xml"
        )
        == "https://assets.transistor.ru/catalog/v3/sites/groups.xml"
    )


def test_companion_url_drops_the_query_of_the_main_file():
    from catalog_importer.services.feed_url import companion_url

    # query принадлежит products.xml; тащить его на справочник нет оснований
    assert (
        companion_url(
            "https://assets.transistor.ru/catalog/v3/sites/products.xml?v=2#top",
            "units.xml",
        )
        == "https://assets.transistor.ru/catalog/v3/sites/units.xml"
    )


def test_companion_url_refuses_a_name_with_a_path():
    from catalog_importer.services.feed_url import companion_url

    # имя спутника приходит из реестра парсеров, но подниматься по дереву
    # им нельзя ни при каких обстоятельствах
    with pytest.raises(ValueError):
        companion_url("https://host/a/b/products.xml", "../secrets.xml")


# ── Transistor узнаётся по хосту ──────────────────────────────────────────


def test_their_host_names_the_parser():
    """Формат виден по адресу, и это единственный способ узнать его дёшево.

    Содержимое сказало бы то же самое, но за него пришлось бы платить
    скачиванием: у этого поставщика выгрузка весит 112 МБ.
    """
    from catalog_importer.services.feed_url import detect_importer_slug

    assert (
        detect_importer_slug("https://assets.transistor.ru/catalog/v3/sites/products.xml")
        == "transistor"
    )


def test_a_foreign_host_is_still_yml_by_default():
    from catalog_importer.services.feed_url import detect_importer_slug

    assert detect_importer_slug("https://supplier.test/export.yml") == "yml"
