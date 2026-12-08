from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.clients.dadata import AddressSuggestion, suggest_address
from app.routers.oauth import get_mobile_session
from app.utils import security
from app.utils.rate_limit import RATE_LIMIT_DEFAULT, limiter

router = APIRouter(tags=["Address"])


class AddressSuggestRequest(BaseModel):
    q: str = Field(..., min_length=1, max_length=200, description="Строка для автодополнения")
    count: int = Field(10, ge=1, le=20, description="Количество подсказок")


@router.post("/address/suggest")
@limiter.limit(RATE_LIMIT_DEFAULT)
async def suggest(
    request: Request,
    body: AddressSuggestRequest,
    current_user: dict = Depends(security.get_current_user),
) -> list[AddressSuggestion]:
    """Автодополнение адресов через DaData. Только для company и specialist."""
    if current_user["user_type"] not in ("company", "specialist", "admin"):
        raise HTTPException(status_code=403, detail="Нет доступа к автодополнению адресов")
    return await suggest_address(body.q, body.count)


@router.post("/customer/address/suggest")
@limiter.limit(RATE_LIMIT_DEFAULT)
async def suggest_for_customer(
    request: Request,
    body: AddressSuggestRequest,
    current_customer: dict = Depends(get_mobile_session),
) -> list[AddressSuggestion]:
    """Автодополнение адресов через DaData для мобильных клиентов."""
    return await suggest_address(body.q, body.count)
