import pytest
from pydantic import ValidationError

from app.models import (
    CategoryMergeRequest,
    CategoryMergeRevertRequest,
    CategoryAuditEntry,
)


def test_merge_request_requires_target():
    req = CategoryMergeRequest(target_id=5)
    assert req.target_id == 5


def test_merge_request_rejects_zero_target():
    # target_id=0 недопустим (0 — это "нет родителя", не категория)
    with pytest.raises(ValidationError):
        CategoryMergeRequest(target_id=0)


def test_revert_request_optional_retarget():
    req = CategoryMergeRevertRequest()
    assert req.target_id is None
    req2 = CategoryMergeRevertRequest(target_id=9)
    assert req2.target_id == 9


def test_audit_entry_serialization():
    entry = CategoryAuditEntry(
        id=1, action="merge", category_id=3, category_name="Краски",
        actor="ai", details={"target_id": 7, "products_moved": 12},
    )
    assert entry.action == "merge"
    assert entry.details["products_moved"] == 12
