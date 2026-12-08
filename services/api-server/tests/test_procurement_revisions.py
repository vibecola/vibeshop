"""История предложения: что считается изменением и что видит дизайнер."""

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.models.procurement import OfferHistoryResponse
from app.repositories.procurement import ProcurementRepository
from app.services.procurement_designer import ProcurementDesignerService, _offer
from app.utils.procurement_revisions import (
    build_snapshot,
    changes_count,
    diff_snapshots,
    history_entries,
    legacy_terms,
    previous_prices,
    revision_kind,
)

NOW = datetime(2026, 11, 1, tzinfo=UTC)


def _item(product_id=1, price=1200000, kind=None, value=None, name="Лампа"):
    return {"product_id": product_id, "name": name, "price_kopecks": price,
            "discount_kind": kind, "discount_value": value}


def _snap(*items, **data):
    return build_snapshot(data, list(items))


def _rev(rev_id, kind, snapshot):
    return {"id": rev_id, "company_id": 5, "kind": kind, "snapshot": snapshot, "created_at": NOW}


def test_snapshot_counts_final_price_and_ignores_item_order():
    a = _snap(_item(2), _item(1, kind="percent", value=10))
    b = _snap(_item(1, kind="percent", value=10), _item(2))
    assert a == b
    assert a["items"][0]["final_price_kopecks"] == 1080000


def test_snapshot_leaves_out_comment_and_manager():
    snapshot = _snap(_item(), comment="срочно", manager_name="Анна", manager_phone="+7")
    assert not {"comment", "manager_name", "manager_phone"} & snapshot.keys()


def test_first_save_and_save_after_withdrawal_are_sent():
    assert revision_kind(None, _snap(_item())) == "sent"
    assert revision_kind({"kind": "withdrawn", "snapshot": _snap(_item())}, _snap(_item())) == "sent"


def test_unchanged_save_writes_nothing_even_if_product_renamed():
    last = {"kind": "sent", "snapshot": _snap(_item(name="Старое"))}
    assert revision_kind(last, _snap(_item(name="Новое"))) is None


@pytest.mark.parametrize(
    "after",
    [
        _snap(_item(price=1300000)),
        _snap(_item(kind="amount", value=500)),
        _snap(_item(), _item(2)),
        _snap(_item(), reward_kind="percent", reward_value=5),
        _snap(_item(), delivery_terms="3 дня"),
        _snap(_item(), service_terms="монтаж"),
        _snap(_item(), terms="Доставка 3 дня"),
        _snap(_item(), delivery_date=date(2026, 12, 1)),
    ],
)
def test_price_discount_set_reward_and_terms_are_changes(after):
    assert revision_kind({"kind": "sent", "snapshot": _snap(_item())}, after) == "updated"


def test_diff_names_each_change():
    before = _snap(_item(1), _item(2, name="Стол"), reward_kind="percent", reward_value=5, delivery_terms="3 дня")
    after = _snap(_item(1, kind="percent", value=10), _item(3, name="Стул"), delivery_terms="5 дней")
    changes = {c["type"]: c for c in diff_snapshots(before, after)}
    assert set(changes) == {
        "item_changed", "item_added", "item_removed", "reward_changed", "terms_changed",
    }
    assert changes["item_changed"]["before"]["final_price_kopecks"] == 1200000
    assert changes["item_changed"]["after"]["final_price_kopecks"] == 1080000
    assert changes["item_removed"]["before"]["name"] == "Стол"
    assert changes["reward_changed"]["before"] == {"kind": "percent", "value": 5}
    assert changes["reward_changed"]["after"] is None
    assert changes["terms_changed"]["after"] == "5 дней"


def test_legacy_to_terms_is_not_a_change():
    last = {"kind": "sent", "snapshot": {**_snap(_item()), "delivery_terms": "3 дня", "service_terms": "монтаж"}}
    last["snapshot"].pop("terms")
    assert revision_kind(last, _snap(_item(), terms="3 дня\nмонтаж")) is None


def test_delivery_date_change_detected():
    changes = diff_snapshots(_snap(_item(), delivery_date=date(2026, 12, 1)), _snap(_item()))
    assert changes == [{"type": "delivery_date_changed", "before": "2026-12-01", "after": None}]


def test_terms_change_detected():
    changes = diff_snapshots(_snap(_item(), terms="а"), _snap(_item(), terms="б"))
    assert changes == [{"type": "terms_changed", "before": "а", "after": "б"}]


def test_legacy_terms_prefers_terms_and_joins_old_fields():
    assert legacy_terms({"terms": " x ", "delivery_terms": "y"}) == "x"
    assert legacy_terms({"delivery_terms": "a", "service_terms": "", "comment": "c"}) == "a\nc"
    assert legacy_terms({}) is None


def test_terms_edit_does_not_hide_previous_price():
    revisions = [
        _rev(1, "sent", _snap(_item())),
        _rev(2, "updated", _snap(_item(kind="percent", value=10))),
        _rev(3, "updated", _snap(_item(kind="percent", value=10), delivery_terms="3 дня")),
    ]
    previous = previous_prices(revisions)
    assert previous[1]["final_price_kopecks"] == 1200000


def test_previous_is_last_different_price_and_empty_when_unchanged():
    revisions = [
        _rev(1, "sent", _snap(_item())),
        _rev(2, "updated", _snap(_item(kind="percent", value=10))),
        _rev(3, "updated", _snap(_item(kind="percent", value=5))),
    ]
    assert previous_prices(revisions)[1]["discount_value"] == 10
    assert previous_prices([_rev(1, "sent", _snap(_item()))]) == {}
    assert previous_prices([]) == {}


def test_withdrawal_does_not_hide_a_price_change_on_resend():
    first = _snap(_item())
    revisions = [
        _rev(1, "sent", first),
        _rev(2, "withdrawn", first),
        _rev(3, "sent", _snap(_item(price=1500000))),
    ]
    assert previous_prices(revisions)[1]["price_kopecks"] == 1200000
    assert changes_count(revisions) == 1
    entries = history_entries(revisions)
    assert [e["kind"] for e in entries] == ["sent", "withdrawn", "sent"]
    assert entries[0]["changes"][0]["type"] == "item_changed"
    assert entries[1]["changes"] == [] and entries[2]["changes"] == []


def test_history_entries_fit_response_model():
    revisions = [
        _rev(1, "sent", _snap(_item(), reward_kind="percent", reward_value=5)),
        _rev(2, "updated", _snap(_item(kind="percent", value=10), delivery_terms="3 дня")),
    ]
    OfferHistoryResponse(offer_id=1, revisions=history_entries(revisions))


def test_card_shows_mark_and_previous_price():
    row = {"id": 1, "company_id": 5, "name": "Свет", "status": "sent", "manager_name": "А", "manager_phone": "+7",
           "created_at": NOW, "updated_at": NOW}
    revisions = [_rev(1, "sent", _snap(_item())), _rev(2, "updated", _snap(_item(kind="percent", value=10)))]
    item = {**_item(kind="percent", value=10), "is_live": True}
    offer = _offer(row, [item], NOW, revisions)
    assert offer.is_changed is True and offer.changes_count == 1
    assert offer.items[0].previous.final_price_kopecks == 1200000
    fresh = _offer(row, [item], NOW, revisions[:1])
    assert fresh.is_changed is False and fresh.items[0].previous is None


@pytest.mark.asyncio
async def test_foreign_offer_history_is_404():
    repo = MagicMock(spec=ProcurementRepository)
    repo.get_offer_for_designer = AsyncMock(return_value=None)
    service = ProcurementDesignerService(MagicMock(), repo, MagicMock(), MagicMock())
    service._specialist = AsyncMock(return_value={"id": 3})
    with pytest.raises(HTTPException) as exc:
        await service.offer_history({"id": 1}, 7)
    assert exc.value.status_code == 404
