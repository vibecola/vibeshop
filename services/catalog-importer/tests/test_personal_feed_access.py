"""Покомпанийные парсеры нельзя подключить, просто назвав их слаг."""

import pytest

from catalog_importer.services import company_settings, intake


class _Deps:
    def __init__(self, pool):
        self.pool = pool


@pytest.mark.asyncio
@pytest.mark.parametrize("slug", ["sonandsova", "apphome_commerceml"])
async def test_personal_parser_refused_without_access(pg_pool, fresh_company_id, slug):
    """Форк читает поля не так, как формат вообще: `sonandsova` достаёт цену из
    текста краткого описания. На чужом каталоге это молча неверные данные, а не
    ошибка, поэтому слаг обязан быть выдан явно."""
    with pytest.raises(intake.CompanyDenied):
        await intake._check_personal_feed_access(_Deps(pg_pool), fresh_company_id, slug)


@pytest.mark.asyncio
async def test_personal_parser_allowed_once_granted(pg_pool, fresh_company_id):
    try:
        await company_settings.grant_importer_access(
            pg_pool, company_id=fresh_company_id, importer_slug="sonandsova"
        )
        await intake._check_personal_feed_access(
            _Deps(pg_pool), fresh_company_id, "sonandsova"
        )
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.company_importer_access WHERE company_id = $1",
            fresh_company_id,
        )


@pytest.mark.asyncio
async def test_transistor_refused_without_access(pg_pool, fresh_company_id):
    """У Transistor причина строже, чем у форков: чужой каталог тут ни при чём.

    Выгрузка качается из-под НАШЕГО дилерского логина, и слаг приходит в
    запросе. Без проверки прав любая компания платформы назвала бы `transistor`
    и получила бы дилерский каталог Arlight, скачанный нашим аккаунтом.
    """
    with pytest.raises(intake.CompanyDenied):
        await intake._check_personal_feed_access(
            _Deps(pg_pool), fresh_company_id, "transistor"
        )


@pytest.mark.asyncio
async def test_ordinary_slugs_are_not_gated(pg_pool, fresh_company_id):
    for slug in ("yml", "tilda", "xlsx"):
        await intake._check_personal_feed_access(_Deps(pg_pool), fresh_company_id, slug)


# ─────────────────────────────────────────────────────────
# Форк подставляется по компании: по URL он неотличим от базового
# ─────────────────────────────────────────────────────────

_TILDA_URL = (
    "https://store.tildaapi.com/api/getproductslist/"
    "?storepartuid=981743280044&recid=2173191693&size=40"
)


@pytest.mark.asyncio
async def test_tilda_url_stays_base_parser_without_the_fork(pg_pool, fresh_company_id):
    slug = await intake._resolve_feed_slug(
        _Deps(pg_pool), fresh_company_id, _TILDA_URL, None
    )
    assert slug == "tilda"


@pytest.mark.asyncio
async def test_granted_fork_replaces_the_base_parser(pg_pool, fresh_company_id):
    """Выдать доступ — необходимое условие, но не достаточное.

    Ссылка магазина на Tilda ни одним символом не отличается от чужой, так что
    по URL форк не опознаётся никогда. Без подмены компания добавляла бы фид,
    получала базовый `tilda`, и всё, ради чего форк написан, не запускалось бы.
    """
    try:
        await company_settings.grant_importer_access(
            pg_pool, company_id=fresh_company_id, importer_slug="sonandsova"
        )
        slug = await intake._resolve_feed_slug(
            _Deps(pg_pool), fresh_company_id, _TILDA_URL, None
        )
        assert slug == "sonandsova"
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.company_importer_access WHERE company_id = $1",
            fresh_company_id,
        )


@pytest.mark.asyncio
async def test_fork_does_not_leak_to_other_formats(pg_pool, fresh_company_id):
    """Форк Tilda не должен подменять YML: базы у них разные."""
    try:
        await company_settings.grant_importer_access(
            pg_pool, company_id=fresh_company_id, importer_slug="sonandsova"
        )
        slug = await intake._resolve_feed_slug(
            _Deps(pg_pool), fresh_company_id, "https://supplier.test/export.yml", None
        )
        assert slug == "yml"
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.company_importer_access WHERE company_id = $1",
            fresh_company_id,
        )


@pytest.mark.asyncio
async def test_explicit_slug_still_wins(pg_pool, fresh_company_id):
    """Ручное переопределение остаётся ручным — доступ проверяется отдельно."""
    slug = await intake._resolve_feed_slug(
        _Deps(pg_pool), fresh_company_id, _TILDA_URL, "tilda"
    )
    assert slug == "tilda"
