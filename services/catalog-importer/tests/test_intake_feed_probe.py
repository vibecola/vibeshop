"""Проба ссылки со стороны сервиса: доступ, парсер и тупики (NEC-545).

`feed_probe.probe` отвечает за файл. Здесь всё остальное: чья это компания,
каким парсером ходить и что отвечать на ссылки, которые скачивать нельзя или
незачем. Тупик, названный исключением, экрану ничего не даёт: проба нажимается
ради ответа, и «400 Bad Request» — это не ответ, а отказ разговаривать.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from catalog_importer.clients.api_server import CompanyAccessDenied
from catalog_importer.services import feed_probe, intake

pytestmark = pytest.mark.asyncio


def _deps(tmp_path: Path) -> intake.Deps:
    return intake.Deps(
        pool=AsyncMock(),
        redis=AsyncMock(),
        api_client=AsyncMock(),
        upload_dir=tmp_path,
        max_upload_mb=10,
        stream_name="catalog_import:imports",
    )


async def test_a_readable_link_comes_back_with_the_url_it_was_asked_about(
    monkeypatch, tmp_path
):
    """Ответ приходит асинхронно, а на экране к этому времени может стоять уже
    другая ссылка: без эха проба ответила бы про не ту."""
    monkeypatch.setattr(
        feed_probe,
        "probe",
        AsyncMock(return_value={"reason": None, "products": 7}),
    )

    answer = await intake.probe_feed_url(
        _deps(tmp_path), company_id=1, url="  https://shop.example/feed.xml  "
    )

    assert answer["url"] == "https://shop.example/feed.xml"
    assert answer["products"] == 7


async def test_the_parser_is_resolved_the_same_way_as_on_creation(
    monkeypatch, tmp_path
):
    """Иначе проба меряла бы один фид, а источник потом читал другой."""
    spy = AsyncMock(return_value={"reason": None})
    monkeypatch.setattr(feed_probe, "probe", spy)

    await intake.probe_feed_url(
        _deps(tmp_path), company_id=1, url="https://shop.example/feed.xml"
    )

    assert spy.await_args.kwargs["slug"] == "yml"


async def test_a_tilda_link_without_its_parameters_is_answered_not_refused(
    tmp_path,
):
    """Без storepartuid API Tilda отвечает «Wrong storepartuid».

    Отказ на создании компания увидела бы как «ссылка не подходит», а проба
    затем и нажимается, чтобы услышать, ЧТО именно с ней не так.
    """
    answer = await intake.probe_feed_url(
        _deps(tmp_path),
        company_id=1,
        url="https://store.tildaapi.com/api/getproductslist/",
    )

    assert answer["reason"] == feed_probe.BAD_URL
    assert "storepartuid" in answer["message"]


async def test_a_google_drive_folder_is_not_probed(tmp_path):
    """Папку Диска подключает поддержка, и скачать её пробой нечем.

    Молчаливая ошибка скачивания сказала бы «ссылка не открылась» про ссылку,
    которая открывается прекрасно.
    """
    answer = await intake.probe_feed_url(
        _deps(tmp_path),
        company_id=1,
        url="https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz012345",
    )

    assert answer["reason"] == feed_probe.DRIVE_FOLDER


async def test_probing_a_foreign_company_is_refused(tmp_path):
    """Проба ходит по сети от нашего имени: без проверки это открытая качалка."""
    deps = _deps(tmp_path)
    deps.api_client.check_company_access.side_effect = CompanyAccessDenied("нет доступа")

    with pytest.raises(intake.CompanyDenied):
        await intake.probe_feed_url(
            deps, company_id=1, url="https://shop.example/feed.xml"
        )


async def test_an_empty_link_is_refused_before_the_network(tmp_path):
    with pytest.raises(intake.BadFeedUrl):
        await intake.probe_feed_url(_deps(tmp_path), company_id=1, url="   ")


# ── Выгрузка за авторизацией ──────────────────────────────────────────────


def _dealer_deps(tmp_path: Path, **extra) -> intake.Deps:
    return intake.Deps(
        pool=AsyncMock(),
        redis=AsyncMock(),
        api_client=AsyncMock(),
        upload_dir=tmp_path,
        max_upload_mb=10,
        stream_name="catalog_import:imports",
        **extra,
    )


_THEIR_FEED = "https://assets.transistor.ru/catalog/v3/sites/products.xml"


async def test_probe_says_when_the_dealer_login_is_not_configured(monkeypatch, tmp_path):
    """Не «фид вернул 403», а прямая причина: это наша настройка, а не их ссылка.

    Проверка бесплатная — в сеть за ней ходить не нужно, — и лучше сказать про
    отсутствующий пароль сейчас, чем через сутки первой неудачной синхронизацией.
    """

    async def fake_probe(url, **kwargs):  # pragma: no cover
        raise AssertionError("до сети доходить не должно")

    monkeypatch.setattr(feed_probe, "probe", fake_probe)

    answer = await intake.probe_feed_url(
        _dealer_deps(tmp_path), company_id=1, url=_THEIR_FEED
    )

    assert answer["reason"] == feed_probe.FETCH_FAILED
    assert "не настроены" in answer["message"]


async def test_a_foreign_feed_is_probed_without_any_login(monkeypatch, tmp_path):
    """Чужая ссылка не должна страдать от того, что у нас нет пароля Transistor."""
    seen: dict = {}

    async def fake_probe(url, **kwargs):
        seen["cookie"] = kwargs.get("cookie")
        return {"reason": None}

    monkeypatch.setattr(feed_probe, "probe", fake_probe)

    await intake.probe_feed_url(
        _dealer_deps(tmp_path), company_id=1, url="https://shop.example/feed.xml"
    )

    assert seen["cookie"] is None


async def test_their_link_is_recognized_by_the_address_alone(monkeypatch, tmp_path):
    """Хост называет формат, и в сеть за этим ходить незачем.

    Замерено на живой ссылке: даже первые байты этот сервер отдаёт 11–21
    секунду — он собирает 112-мегабайтный файл. Столько человек ждёт, чтобы
    просто сохранить источник, а на проде это ещё и упиралось в таймаут шлюза.
    """

    async def fake_probe(url, **kwargs):  # pragma: no cover
        raise AssertionError("в сеть ходить не должны")

    monkeypatch.setattr(feed_probe, "probe", fake_probe)

    deps = _dealer_deps(
        tmp_path, transistor_login="dealer@example.com", transistor_password="s3cret"
    )
    answer = await intake.probe_feed_url(deps, company_id=1, url=_THEIR_FEED)

    assert answer["reason"] is None
    assert answer["importer_slug"] == "transistor"
    assert answer["format_label"]
    assert answer["products"] is None
    assert "синхрониз" in (answer["message"] or "")


async def test_a_foreign_link_is_still_opened_and_looked_into(monkeypatch, tmp_path):
    """Узнавание по хосту — исключение для одного поставщика, а не новое правило."""
    seen: dict = {}

    async def fake_probe(url, **kwargs):
        seen["url"] = url
        return {"reason": None}

    monkeypatch.setattr(feed_probe, "probe", fake_probe)

    await intake.probe_feed_url(
        _dealer_deps(tmp_path), company_id=1, url="https://shop.example/feed.xml"
    )

    assert seen["url"] == "https://shop.example/feed.xml"
