"""Своя позиция в предложении: товар, которого нет в каталоге компании на сайте."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.models.procurement import OfferInput
from app.repositories.account_content import _REFERENCED_ELSEWHERE_SQL
from app.services.procurement_company import ProcurementCompanyService
from app.services.procurement_designer import _accepted_item, _offer
from app.services.procurement_shared import custom_file_urls, offer_item
from app.utils.procurement_revisions import build_snapshot, diff_snapshots, item_key, previous_prices, revision_kind
from tests.test_procurement_company_service import COMPANY_USER, OFFER_ROW, REQUEST

pytestmark = pytest.mark.asyncio

PHOTO = {
    "url": "https://s3/b/procurement/abc.jpg",
    "thumbnail_url": "https://s3/b/procurement/abc_thumb512.webp",
    "kind": "image",
    "original_name": "люстра.jpg",
}
PDF = {"url": "https://s3/b/procurement/pdf/1.pdf", "kind": "pdf", "original_name": "паспорт.pdf"}
CUSTOM = {"name": "Люстра Arte", "description": "Латунь, 8 ламп", "price_kopecks": 1_200_000}


@pytest.fixture
def repo():
    r = MagicMock()
    r.get_request_for_company = AsyncMock(return_value=dict(REQUEST))
    r.get_company_offer = AsyncMock(return_value=None)
    r.fetch_company_products = AsyncMock(return_value=[{
        "id": 1, "name": "Бра", "price": 1000, "is_published": True, "deleted_at": None,
        "group_deleted_at": None, "category_id": 260,
    }])
    r.upsert_offer = AsyncMock(return_value=(dict(OFFER_ROW), None))
    r.delete_offer = AsyncMock(return_value="deleted")
    r.list_offer_items = AsyncMock(return_value=[])
    r.mark_viewed_by_company = AsyncMock(return_value=False)
    r.list_files = AsyncMock(return_value=[])
    return r


@pytest.fixture
def service(repo):
    notifier = MagicMock(notify_new_offer=AsyncMock(), request_changed=AsyncMock())
    return ProcurementCompanyService(MagicMock(), repo, notifier, MagicMock(get_id_by_user_id=AsyncMock()))


def _body(*items, **over) -> OfferInput:
    data = {"items": list(items), "manager_name": "Иван", "manager_phone": "+7 1"}
    data.update(over)
    return OfferInput(**data)


def _row(**over) -> dict:
    row = {
        "id": 1, "offer_id": 9, "product_id": None, "name": "Люстра Arte", "custom_name": "Люстра Arte",
        "custom_description": "Латунь", "custom_files": [{**PHOTO, "size_bytes": 0}, {**PDF, "size_bytes": 10}],
        "price_kopecks": 1_200_000, "price_from": True, "discount_kind": None, "discount_value": None,
        "image_url": None, "catalog_price_kopecks": None, "is_live": True,
    }
    row.update(over)
    return row


# ---------------------------------------------------------------------------
# Модель
# ---------------------------------------------------------------------------


def test_custom_item_needs_name_and_price():
    with pytest.raises(ValidationError, match="Укажите название"):
        _body({"price_kopecks": 100})
    with pytest.raises(ValidationError, match="Укажите цену"):
        _body({"name": "Люстра"})


def test_catalog_item_takes_no_custom_fields():
    with pytest.raises(ValidationError, match="берутся из карточки"):
        _body({"product_id": 1, "price_kopecks": 100})
    with pytest.raises(ValidationError, match="берутся из карточки"):
        _body({"product_id": 1, "files": [PHOTO]})


def test_custom_item_name_is_trimmed_and_duplicates_refused():
    body = _body({**CUSTOM, "name": "  Люстра  "}, {"product_id": 1})
    assert body.items[0].name == "Люстра" and body.items[0].is_custom
    with pytest.raises(ValidationError, match="повторяется"):
        _body(CUSTOM, {**CUSTOM, "name": "люстра ARTE"})


def test_custom_item_file_limit():
    files = [{**PHOTO, "url": f"https://s3/b/procurement/{i}.jpg", "thumbnail_url": None} for i in range(11)]
    with pytest.raises(ValidationError):
        _body({**CUSTOM, "files": files})


# ---------------------------------------------------------------------------
# Сервис компании
# ---------------------------------------------------------------------------


async def test_put_offer_stores_custom_item_with_verified_files(service, repo):
    verified = [{**PHOTO, "size_bytes": 0}, {**PDF, "thumbnail_url": None, "size_bytes": 2048}]
    with patch("app.services.procurement_company.verify_uploaded", AsyncMock(return_value=verified)) as verify:
        await service.put_offer(
            COMPANY_USER, 7, _body({**CUSTOM, "price_from": True, "files": [PHOTO, PDF]}, {"product_id": 1})
        )
    assert [f.url for f in verify.await_args.args[0]] == [PHOTO["url"], PDF["url"]]
    # Каталог спрашивают только о товарах каталога.
    assert repo.fetch_company_products.await_args.args == (5, [1])
    custom, product = repo.upsert_offer.await_args.args[3]
    assert custom["product_id"] is None and custom["custom_name"] == "Люстра Arte"
    assert custom["price_kopecks"] == 1_200_000 and custom["price_from"] is True
    assert custom["custom_files"][1] == {
        "url": PDF["url"], "thumbnail_url": None, "kind": "pdf", "original_name": "паспорт.pdf", "size_bytes": 2048,
    }
    assert product["product_id"] == 1


async def test_custom_item_without_files_skips_bucket(service, repo):
    with patch("app.services.procurement_company.verify_uploaded", AsyncMock()) as verify:
        await service.put_offer(COMPANY_USER, 7, _body(CUSTOM))
    verify.assert_not_awaited()
    repo.fetch_company_products.assert_awaited_once_with(5, [])


async def test_custom_item_amount_discount_cannot_exceed_price(service, repo):
    with pytest.raises(HTTPException) as exc:
        await service.put_offer(
            COMPANY_USER, 7, _body({**CUSTOM, "discount_kind": "amount", "discount_value": 1_200_001})
        )
    assert exc.value.status_code == 422 and "Люстра Arte" in exc.value.detail
    repo.upsert_offer.assert_not_awaited()


async def test_dropped_custom_files_are_released(service, repo, released):
    kept = {**PHOTO, "size_bytes": 0}
    # Прежние позиции отдаёт сама запись, из своей транзакции.
    repo.upsert_offer.return_value = (
        {**OFFER_ROW, "replaced_items": [{"custom_files": [kept, {**PDF, "size_bytes": 1}]}]},
        None,
    )
    repo.list_offer_items.return_value = [_row(custom_files=[kept])]
    with patch("app.services.procurement_company.verify_uploaded", AsyncMock(return_value=[kept])):
        await service.put_offer(COMPANY_USER, 7, _body({**CUSTOM, "files": [PHOTO]}))
    assert released == [[PDF["url"]]]


async def test_withdraw_releases_custom_files(service, repo, released):
    repo.get_company_offer.return_value = dict(OFFER_ROW)
    repo.list_offer_items.return_value = [_row(custom_files=[{**PHOTO, "size_bytes": 0}])]
    await service.withdraw_offer(COMPANY_USER, 7)
    assert sorted(released[0]) == sorted([PHOTO["url"], PHOTO["thumbnail_url"]])


# ---------------------------------------------------------------------------
# Ответ, снимок, история
# ---------------------------------------------------------------------------


def test_offer_item_for_custom_row():
    item = offer_item(_row())
    assert item.kind == "custom" and item.product_id is None and item.price_from is True
    assert item.description == "Латунь" and item.is_live is True and item.catalog_price_kopecks is None
    # Обложка — превью первой картинки, PDF обложкой не бывает.
    assert item.image_url == PHOTO["thumbnail_url"]
    assert [f.kind for f in item.files] == ["image", "pdf"]


def test_offer_item_for_catalog_row_is_unchanged():
    item = offer_item(_row(product_id=4, custom_name=None, custom_files=[], price_from=False, name="Бра",
                           image_url="p.jpg", is_live=False))
    assert item.kind == "product" and item.product_id == 4 and item.files == [] and item.is_live is False


def test_custom_file_urls_collect_originals_and_thumbs():
    assert custom_file_urls([_row(), _row(product_id=1, custom_files=[])]) == {
        PHOTO["url"], PHOTO["thumbnail_url"], PDF["url"]
    }


def test_accepted_snapshot_keeps_custom_item_whole():
    item = _accepted_item(_row())
    assert item["kind"] == "custom" and item["description"] == "Латунь" and item["price_from"] is True
    assert [f["url"] for f in item["files"]] == [PHOTO["url"], PDF["url"]]
    assert "kind" not in _accepted_item(_row(product_id=4, name="Бра", custom_files=[]))


def test_revisions_track_custom_items_by_name():
    first = build_snapshot({}, [{"name": "Люстра", "price_kopecks": 100}, {"product_id": 3, "price_kopecks": 5}])
    assert [item_key(i) for i in first["items"]] == [3, "custom:люстра"]
    same = build_snapshot({}, [{"name": "ЛЮСТРА ", "price_kopecks": 100}, {"product_id": 3, "price_kopecks": 5}])
    assert revision_kind({"kind": "sent", "snapshot": first}, same) is None

    priced_from = build_snapshot({}, [{"name": "Люстра", "price_kopecks": 100, "price_from": True},
                                      {"product_id": 3, "price_kopecks": 5}])
    assert revision_kind({"kind": "sent", "snapshot": first}, priced_from) == "updated"
    assert [c["type"] for c in diff_snapshots(first, priced_from)] == ["item_changed"]

    previous = previous_prices([{"snapshot": first}, {"snapshot": priced_from}])
    assert previous["custom:люстра"]["price_from"] is False


def test_catalog_snapshot_shape_is_unchanged():
    # Старые ревизии в базе без новых ключей: товар каталога пишется как прежде.
    snapshot = build_snapshot({}, [{"product_id": 3, "name": "Бра", "price_kopecks": 5}])
    assert set(snapshot["items"][0]) == {
        "product_id", "name", "price_kopecks", "discount_kind", "discount_value", "final_price_kopecks"
    }


def test_designer_card_marks_previous_price_of_custom_item():
    before = build_snapshot({}, [{"name": "Люстра Arte", "price_kopecks": 1_500_000}])
    after = build_snapshot({}, [{"name": "Люстра Arte", "price_kopecks": 1_200_000}])
    offer = _offer(
        {**OFFER_ROW, "name": "ООО", "logo_url": None},
        [_row(price_from=False)],
        None,
        [{"kind": "sent", "snapshot": before}, {"kind": "updated", "snapshot": after}],
    )
    assert offer.items[0].previous.price_kopecks == 1_500_000 and offer.items[0].previous.custom is True


def test_files_of_custom_items_count_as_references():
    assert "procurement_offer_items" in _REFERENCED_ELSEWHERE_SQL
    assert "custom_files" in _REFERENCED_ELSEWHERE_SQL


async def test_company_upload_checks_access(service, repo):
    with pytest.raises(HTTPException) as exc:
        await service.init_pdf({"id": 1, "user_type": "specialist"})
    assert exc.value.status_code == 403
    # Непроверенная компания вне пилота файлы не грузит: иначе это бесплатный хостинг.
    repo.company_can_answer = AsyncMock(return_value=False)
    with pytest.raises(HTTPException) as exc:
        await service.init_pdf(COMPANY_USER)
    assert exc.value.status_code == 403
    repo.company_can_answer.return_value = True
    with patch("app.services.procurement_uploads.s3.generate_upload_post",
               AsyncMock(return_value={"url": "u", "fields": {}})):
        resp = await service.init_pdf(COMPANY_USER)
    assert "/procurement/pdf/" in resp.file_url and resp.file_url.endswith(".pdf")


async def test_offer_save_and_withdraw_signal_own_company(service, repo):
    await service.put_offer(COMPANY_USER, 7, _body({"product_id": 1}))
    await service.withdraw_offer(COMPANY_USER, 7)
    # Число «новых» в меню компании и её другие вкладки узнают о своём же ответе.
    assert [c.args for c in service.notifier.signal_users.call_args_list] == [
        (7, "offer_updated", [20]),
        (7, "offer_withdrawn", [20]),
    ]


async def test_opening_unread_request_marks_it_and_signals_own_tabs(service, repo):
    repo.mark_viewed_by_company.return_value = True
    await service.get_request(COMPANY_USER, 7)
    # Отметка на прочитанную версию проекта (`content_at`), а не на «сейчас».
    repo.mark_viewed_by_company.assert_awaited_once_with(7, 5, REQUEST["content_at"], "cabinet")
    service.notifier.signal_users.assert_called_once_with(7, "request_viewed", [20])


async def test_opening_from_email_link_passes_source(service, repo):
    await service.get_request(COMPANY_USER, 7, "email")
    assert repo.mark_viewed_by_company.await_args.args[-1] == "email"


async def test_reopening_read_request_sends_nothing(service, repo):
    await service.get_request(COMPANY_USER, 7)
    service.notifier.signal_users.assert_not_called()


def test_company_unread_counter_uses_views():
    from app.repositories.procurement import _UNREAD_FOR_COMPANY_SQL

    flat = " ".join(_UNREAD_FOR_COMPANY_SQL.split())
    assert "procurement_request_views" in flat
    assert "v.viewed_at >= COALESCE(r.content_updated_at, r.created_at)" in flat
    assert flat.startswith("(r.status = 'open'")
    assert "v.request_id = r.id AND v.company_id = $1" in flat


async def test_card_without_content_stamp_marks_creation_time(service, repo):
    """Строка без `content_at` (старый ответ репозитория): отметка всё равно не «сейчас»."""
    repo.get_request_for_company.return_value = {**REQUEST, "content_at": None}
    await service.get_request(COMPANY_USER, 7)
    repo.mark_viewed_by_company.assert_awaited_once_with(7, 5, REQUEST["created_at"], "cabinet")


def test_custom_item_description_or_files_change_is_a_change():
    from app.utils.procurement_revisions import same_offer

    base = {"name": "Диван", "price_kopecks": 100, "custom_description": "серый", "custom_files": [{"url": "a"}]}
    before = build_snapshot({}, [base])
    assert not same_offer(before, build_snapshot({}, [{**base, "custom_description": "бежевый"}]))
    assert not same_offer(before, build_snapshot({}, [{**base, "custom_files": [{"url": "b"}]}]))
    assert same_offer(before, build_snapshot({}, [dict(base)]))
    changed = diff_snapshots(before, build_snapshot({}, [{**base, "custom_description": "бежевый"}]))
    assert [c["type"] for c in changed] == ["item_details_changed"]


async def test_files_of_all_custom_items_are_verified_in_one_pass(service, repo):
    second = {**PHOTO, "url": "https://s3/b/procurement/x.jpg", "thumbnail_url": None}
    verified = [{**PHOTO, "size_bytes": 0}, {**second, "size_bytes": 0}]
    with patch("app.services.procurement_company.verify_uploaded", AsyncMock(return_value=verified)) as verify:
        await service.put_offer(
            COMPANY_USER, 7, _body({**CUSTOM, "files": [PHOTO]}, {**CUSTOM, "name": "Второй", "files": [second]})
        )
    verify.assert_awaited_once()
    assert [f.url for f in verify.await_args.args[0]] == [PHOTO["url"], second["url"]]
