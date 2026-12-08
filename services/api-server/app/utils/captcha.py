import httpx
from fastapi import HTTPException

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("utils.captcha")


async def verify_captcha(cap_token: str | None) -> None:
    """Проверяет токен капчи. Выбрасывает HTTPException при неудаче.

    В dev проверка выключена (settings.captcha_enabled): иначе логин и
    регистрация локально требуют поднятого сервиса cap с ключами, совпадающими
    с фронтовыми, а без него отвечают 400/503. Токен при этом не проверяется
    даже если он пришёл — «капча не обязательна» должно работать одинаково и
    для запроса без токена, и для запроса с протухшим.
    """
    if not settings.captcha_enabled:
        logger.debug("Captcha check skipped: disabled for ENV=%s", settings.ENV)
        return
    if not cap_token:
        logger.warning("Captcha rejected: no token provided")
        raise HTTPException(status_code=400, detail="Проверка не пройдена")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            verify_url = f"{settings.CAP_INTERNAL_URL}/{settings.CAP_SITE_KEY}/siteverify"
            r = await client.post(verify_url, json={
                "secret": settings.CAP_SECRET_KEY,
                "response": cap_token,
            })
            data = r.json()
    except Exception as e:
        logger.error("Captcha service unavailable: %s", e)
        raise HTTPException(status_code=503, detail="Сервис временно недоступен")
    if not data.get("success"):
        logger.warning("Captcha rejected: token invalid, response=%s", data)
        raise HTTPException(status_code=400, detail="Проверка не пройдена")
