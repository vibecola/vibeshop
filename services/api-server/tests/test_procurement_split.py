# ruff: noqa: F811 -- imported pytest fixtures are resolved by parameter name
import pytest
from fastapi import HTTPException

from app.models.procurement import RequestSplit
from tests.test_procurement_designer_service import (  # noqa: F401 -- pytest fixtures
    NOW,
    SPECIALIST_USER,
    catalog,
    categorizer,
    conn,
    journal,
    pool,
    repo,
    service,
    specialists,
)


def body():
    return RequestSplit(expected_updated_at=NOW, source_text="Люстра в гостиную", requests=[
        {"text": "Люстра", "category_id": 260},
        {"text": "Бра", "category_id": 261},
    ])


@pytest.mark.asyncio
async def test_split_preserves_original_and_offers_and_uses_one_transaction(service, repo, conn, journal):
    repo.replace_request.return_value = True
    await service.split_request(SPECIALIST_USER, 11, body())
    repo.replace_request.assert_awaited_once_with(11, NOW, conn)
    assert all(call.args[2] is conn for call in repo.create_request.await_args_list)
    assert repo.create_request.await_count == 2
    repo.delete_request.assert_not_awaited()
    repo.update_request.assert_not_awaited()
    repo.set_offer_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_split_parts_inherit_the_mailing_of_the_original(service, repo, conn):
    """Компании, получившие исходную заявку, не получают «Новая заявка» по каждой части."""
    repo.replace_request.return_value = True
    await service.split_request(SPECIALIST_USER, 11, body())
    repo.inherit_notified.assert_awaited_once()
    source, targets, used = repo.inherit_notified.await_args.args
    assert source == 11 and used is conn
    assert len(targets) == 2


@pytest.mark.asyncio
async def test_stale_or_double_split_cannot_add_duplicates(service, repo):
    repo.replace_request.return_value = False
    with pytest.raises(HTTPException) as exc:
        await service.split_request(SPECIALIST_USER, 11, body())
    assert exc.value.status_code == 409
    repo.create_request.assert_not_awaited()


@pytest.mark.asyncio
async def test_over_limit_rolls_back_original_replacement(service, repo, conn):
    repo.replace_request.return_value = True
    repo.list_project_requests.return_value *= 60
    with pytest.raises(HTTPException) as exc:
        await service.split_request(SPECIALIST_USER, 11, body())
    assert exc.value.status_code == 422
    assert conn.transaction.return_value.__aexit__.await_args.args[0] is HTTPException


@pytest.mark.asyncio
async def test_archived_project_cannot_split(service, repo):
    repo.lock_project_status.return_value = "archived"
    with pytest.raises(HTTPException) as exc:
        await service.split_request(SPECIALIST_USER, 11, body())
    assert exc.value.status_code == 409
    repo.replace_request.assert_not_awaited()


@pytest.mark.asyncio
async def test_replaced_position_cannot_be_reopened(service, repo):
    from app.models.procurement import RequestUpdate

    repo.lock_request.return_value["replaced_at"] = NOW
    with pytest.raises(HTTPException) as exc:
        await service.update_request(SPECIALIST_USER, 11, RequestUpdate(closed=False))
    assert exc.value.status_code == 409
    repo.update_request.assert_not_awaited()
