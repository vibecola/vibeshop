"""Вопрос «есть ли у браузера сессия», на который гость получает 200, а не 401.

Страница входа при загрузке сама проверяет, не вошёл ли человек уже, — чтобы
увести его в кабинет, не показывая форму. Раньше она сразу спрашивала
`GET /api/users/me` и на 401 звала `POST /api/auth/refresh` дважды (второй шанс
на проигранную гонку ротации): у гостя без единого клика выходило два POST с
ответом 401 на каждую загрузку. CrowdSec-сценарий
`LePresidente/http-generic-401-bf` (второй документ в
`crowdsecurity/http-generic-bf`, а тот в `base-http-scenarios` коллекции nginx)
считает именно POST с 401: `capacity: 5` при `leakspeed: 10s`, и три F5 на
`/login` давали бан на четыре часа.

Ответ здесь — всегда 200: жив ли access-токен и пришла ли refresh-кука. Живость
refresh не проверяется — это была бы ротация, а GET её делать не должен. Мёртвая
пара ответит на refresh 401 один раз и снимется вместе с ним, так что следующая
загрузка уже гостевая и чистая.

Кто вошёл, здесь не говорится намеренно. Это решает `/api/users/me`, и только
он: он читает пользователя из БД, и сессия удалённого аккаунта получает там 404,
а не редирект в кабинет, откуда гейт вернул бы её на вход — по кругу.

Путь под `/api/auth` не случаен: refresh-кука выставлена на `path=/api/auth`, и
в любом другом месте сервер её просто не увидит. По той же причине роутер в
`build_web()`, а не в `build_v1()`: под `/api/v1/auth/...` куку браузер не
принесёт, а у приложения своя авторизация, и этот вопрос ему незачем.

Существующие 401 (`/api/users/me`, `/api/auth/refresh`) не меняются: на них
держатся гейты кабинета, `auth-guard.js` и повтор запроса в `apiFetch`.
"""

from fastapi import APIRouter, Depends, Request

from app.models.users import SessionStateResponse
from app.utils import security

router = APIRouter(tags=["Users"])


@router.get(
    "/auth/session",
    response_model=SessionStateResponse,
    summary="Есть ли у браузера сессия (без 401)",
    description=(
        "Всегда 200. `authenticated` — жив ли access-токен из куки, `refreshable` — "
        "пришла ли refresh-кука, то есть есть ли смысл звать `POST /api/auth/refresh`. "
        "Оба `false` — гость, спрашивать `/api/users/me` незачем."
    ),
)
async def session_state(
    request: Request,
    current_user: dict | None = Depends(security.get_current_user_optional),
) -> SessionStateResponse:
    return SessionStateResponse(
        authenticated=current_user is not None,
        refreshable=bool(request.cookies.get("refresh_token")),
    )
