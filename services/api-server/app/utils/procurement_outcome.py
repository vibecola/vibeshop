"""Итог заявки для компании, ответившей на неё: одно слово вместо пары статусов."""

from __future__ import annotations

from app.models.procurement import OfferOutcome


def offer_outcome(request_status: str, offer_status: str | None) -> OfferOutcome | None:
    """None — итога ещё нет (заявка открыта, предложение живое или его не было)."""
    if offer_status is None:
        return None
    if offer_status == "accepted":
        return "won"
    if request_status == "closed":
        return "lost"
    if request_status == "cancelled":
        return "cancelled"
    return None
