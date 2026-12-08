from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class ProductPublishDecision:
    can_publish: bool
    reasons: list[str]
    missing_axis_attrs: list[str]


def _has_price(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, Decimal):
        return True
    return True


def evaluate_product_publish_readiness(
    readiness: Mapping[str, Any],
    *,
    publish_after_upload: bool,
    expected_company_id: int | None = None,
    require_variation_axes: bool = False,
) -> ProductPublishDecision:
    """Return the shared decision for whether a product may become published."""
    reasons: list[str] = []

    if not publish_after_upload:
        reasons.append("publish_after_upload_false")

    if readiness.get("exists", True) is False:
        reasons.append("product_not_found")
        return ProductPublishDecision(False, reasons, [])

    if (
        expected_company_id is not None
        and readiness.get("company_id") is not None
        and readiness["company_id"] != expected_company_id
    ):
        reasons.append("wrong_company")

    if readiness.get("group_deleted_at") is not None or readiness.get("group_is_active") is False:
        reasons.append("product_deleted")

    if not _has_price(readiness.get("price")):
        reasons.append("missing_price")

    if int(readiness.get("image_count") or 0) < 1:
        reasons.append("missing_images")

    missing_axis_attrs = [
        str(attr)
        for attr in (readiness.get("missing_axis_attrs") or [])
        if attr is not None
    ]
    if require_variation_axes and missing_axis_attrs:
        reasons.append("missing_variation_axis_attrs")

    return ProductPublishDecision(
        can_publish=not reasons,
        reasons=reasons,
        missing_axis_attrs=missing_axis_attrs,
    )
