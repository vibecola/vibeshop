"""Ручные мобильные рассылки в админке."""

from datetime import UTC
from typing import Annotated

from fastapi import APIRouter, Path, Response

from app.clients import notifications
from app.models.app_notifications import (
    AccountPushInput,
    AudienceResponse,
    CampaignInput,
    CampaignListResponse,
    CampaignResponse,
    TestNotificationInput,
)
from app.utils.admin_auth import AdminUserDep
from generated import notifications_pb2 as pb

router = APIRouter(prefix="/admin/app-notifications", tags=["Admin App Notifications"])
CampaignId = Annotated[int, Path(ge=1, le=2**63 - 1)]


def _campaign_data(campaign: pb.Campaign) -> CampaignResponse:
    return CampaignResponse(
        id=str(campaign.id),
        title=campaign.title,
        body=campaign.body,
        deep_link=campaign.deep_link,
        expires_at=campaign.expires_at or None,
        created_at=campaign.created_at or None,
        started_at=campaign.started_at or None,
        status=campaign.status,
        accepted=campaign.accepted,
        pending=campaign.pending,
        skipped=campaign.skipped,
        failed=campaign.failed,
        target_account_id=str(campaign.target_account_id) if campaign.target_account_id else None,
    )


@router.get("/audience")
async def get_audience(_: AdminUserDep) -> AudienceResponse:
    audience = await notifications.call("GetAudience", pb.Empty())
    return AudienceResponse(
        enabled_accounts=audience.enabled_accounts,
        os_allowed_accounts=audience.os_allowed_accounts,
        reachable_accounts=audience.reachable_accounts,
        guest_allowed_installations=audience.guest_allowed_installations,
        guest_reachable_installations=audience.guest_reachable_installations,
        reachable_devices=audience.reachable_devices,
    )


@router.get("/campaigns")
async def list_campaigns(_: AdminUserDep) -> CampaignListResponse:
    result = await notifications.call("ListCampaigns", pb.Empty())
    return CampaignListResponse(campaigns=[_campaign_data(campaign) for campaign in result.campaigns])


@router.get("/campaigns/{campaign_id}")
async def get_campaign(campaign_id: CampaignId, _: AdminUserDep) -> CampaignResponse:
    campaign = await notifications.call("GetCampaign", pb.CampaignKey(id=campaign_id))
    return _campaign_data(campaign)


async def _save_campaign(campaign_id: int, admin_id: int, data: CampaignInput) -> CampaignResponse:
    campaign = await notifications.call(
        "SaveCampaign",
        pb.SaveCampaignRequest(
            id=campaign_id,
            admin_id=admin_id,
            title=data.title,
            body=data.body,
            deep_link=data.deep_link,
            expires_at=data.expires_at.astimezone(UTC).isoformat(),
        ),
    )
    return _campaign_data(campaign)


@router.post("/campaigns", status_code=201)
async def create_campaign(data: CampaignInput, admin: AdminUserDep) -> CampaignResponse:
    return await _save_campaign(0, admin["id"], data)


@router.patch("/campaigns/{campaign_id}")
async def edit_campaign(campaign_id: CampaignId, data: CampaignInput, admin: AdminUserDep) -> CampaignResponse:
    return await _save_campaign(campaign_id, admin["id"], data)


@router.post("/campaigns/{campaign_id}/start")
async def start_campaign(campaign_id: CampaignId, admin: AdminUserDep) -> CampaignResponse:
    campaign = await notifications.call("StartCampaign", pb.CampaignAction(id=campaign_id, admin_id=admin["id"]))
    return _campaign_data(campaign)


@router.post("/campaigns/{campaign_id}/test", status_code=204)
async def send_test(campaign_id: CampaignId, data: TestNotificationInput, admin: AdminUserDep) -> Response:
    await notifications.call(
        "SendTest",
        pb.SendTestRequest(id=campaign_id, admin_id=admin["id"], account_id=data.account_id),
    )
    return Response(status_code=204)


@router.post("/account-pushes", status_code=202)
async def send_account_push(data: AccountPushInput, admin: AdminUserDep) -> CampaignResponse:
    campaign = await notifications.call(
        "SendAccountPush",
        pb.SendAccountPushRequest(
            account_id=data.account_id,
            admin_id=admin["id"],
            request_id=str(data.request_id),
            title=data.title,
            body=data.body,
            deep_link=data.deep_link,
        ),
    )
    return _campaign_data(campaign)
