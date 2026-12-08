"""
Rate Limiting middleware для защиты от brute-force атак.
Использует slowapi для ограничения частоты запросов.
"""
from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.config import settings

# Создаем лимитер с идентификацией по IP.
# enabled читается из RATE_LIMIT_ENABLED (env), чтобы на нагрузочном
# тестировании прода лимиты можно было снять без деплоя — одной переменной,
# а не правкой decorators по всем роутерам. slowapi проверяет self.enabled
# в самом начале _check_request_limit, так что при False декораторы @limiter.limit
# становятся no-op глобально.
limiter = Limiter(key_func=get_remote_address, enabled=settings.RATE_LIMIT_ENABLED)


async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """
    Обработчик превышения лимита запросов.
    Возвращает понятное сообщение об ошибке.
    """
    return JSONResponse(
        status_code=429,
        content={
            "status": "error",
            "text": "Слишком много запросов. Пожалуйста, подождите немного.",
            "retry_after": exc.detail
        }
    )


# Декораторы для разных лимитов
# Использование: @limiter.limit("5/minute") над эндпоинтом
# Форматы: "100/day", "10/hour", "5/minute", "1/second"

# Пресеты для удобства
RATE_LIMIT_AUTH = "5/minute"          # Для аутентификации (защита от brute-force)
RATE_LIMIT_REGISTER = "3/minute"      # Для регистрации
RATE_LIMIT_DEFAULT = "60/minute"      # Для обычных запросов
RATE_LIMIT_STRICT = "10/minute"       # Для чувствительных операций
RATE_LIMIT_INVITE_LOOKUP = "5/minute" # Для проверки инвайт-кода (защита от перебора)

# Общий поиск приложения (POST /search) — то же значение, что у
# nginx перед публичным Typesense (zone=typesense_search в
# services/nginx/default.conf), и по той же причине: за одним адресом
# мобильного оператора (CGNAT) сидят сотни и тысячи людей, а лимит считается
# по IP. Поиск переезжает в api-server из Typesense, и прежние 120 в минуту
# сузили бы его в 25 раз: несколько человек, одновременно набирающих запрос за
# одним адресом, получали бы 429 на весь экран поиска. Живой сценарий — единицы
# запросов в секунду на человека, так что это предохранитель от долбёжки, а
# не ограничение пользователя.
#
# Два лимита вместо одного "50/second": у slowapi фиксированное окно без
# запаса, и 51-й запрос в секунде сразу получал бы 429, тогда как nginx
# пропускает всплеск до 200 сверх темпа (burst=200 nodelay). Минутный лимит
# держит тот же средний темп — 50 в секунду, секундный допускает всплеск.
# Выше поднимать незачем: у api-server один воркер, и лимит на адрес выше его
# собственного потолка уже ничего не защищает.
RATE_LIMIT_SEARCH = "3000/minute;250/second"
