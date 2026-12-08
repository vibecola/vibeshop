import asyncpg
from fastapi import APIRouter, Depends, Response

from app.database import get_db_pool
from app.services.admin_content_gap_export import export_content_gaps
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin", tags=["Admin"])


@router.get("/content-gaps.xlsx", response_class=Response)
async def download_content_gaps(
    _admin: AdminUserDep,
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> Response:
    return Response(
        content=await export_content_gaps(pool),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="content-gaps.xlsx"',
            "Cache-Control": "no-store",
        },
    )
