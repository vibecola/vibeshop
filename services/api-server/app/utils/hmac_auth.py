"""HMAC-аутентификация для публичных эндпоинтов мобильного приложения."""
import hashlib
import hmac
import time

from fastapi import Depends, HTTPException, Request, status

from app.config import settings
from app.redis import SafeRedis, get_redis
from app.utils.logging import get_logger

logger = get_logger("hmac")

_WINDOW_SECONDS = 10
_NONCE_TTL = 30
_REJECT = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Недействительная подпись",
)
# Отказ при ненастроенном секрете — отдельный от _REJECT и с другим кодом.
# 503, а не 401: клиент всё сделал правильно, сломан сервер, и мобильное
# приложение по 401 уводит пользователя в перелогин — то есть чинило бы не ту
# проблему. Текст намеренно не называет причину: подсказывать снаружи, какого
# секрета не хватает, незачем — в логе и Sentry она есть полностью.
_NOT_CONFIGURED = HTTPException(
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    detail="Сервис временно недоступен",
)


def _sig8(sig: str | None) -> str:
    """Префикс подписи для логов (не секрет, лишь для сравнения «дошло/совпало»)."""
    return (sig[:8] + "…") if sig else "—"


async def verify_hmac_signature(
    request: Request,
    redis: SafeRedis = Depends(get_redis),
) -> None:
    # Второй рубеж к прод-валидатору в config.py (NEC-465). Валидатор не даёт
    # проду стартовать без секрета, но он один: не-прод контуры под него не
    # попадают, а Settings в рантайме патчат тесты и скрипты. Пустой секрет
    # здесь означает, что подпись сходится у кого угодно, — считать её нельзя
    # ни при каких условиях, поэтому проверка стоит ДО разбора заголовков.
    if not settings.MOBILE_HMAC_SECRET.strip():
        logger.error(
            "HMAC отключён: MOBILE_HMAC_SECRET пуст — запрос к %s отклонён. "
            "Секрет не смонтировался (docker secret mobile_hmac_secret): "
            "с пустым ключом подпись подделывает кто угодно.",
            request.url.path,
        )
        raise _NOT_CONFIGURED

    ts_raw = request.headers.get("X-Timestamp")
    sig = request.headers.get("X-Signature")
    # Опциональный per-request nonce. Без него подпись зависит только от ts
    # (в секундах), и два запроса в одну секунду дают одинаковую подпись —
    # второй отклоняется replay-защитой. Это ломает пачки событий (трекинг).
    # С nonce подпись уникальна на каждый запрос. Заголовок опционален ради
    # обратной совместимости со старыми сборками мобилки, которые его не шлют.
    nonce = request.headers.get("X-Nonce", "")

    # Что вообще дошло до сервера (видно при LOG_LEVEL=DEBUG).
    logger.debug(
        "HMAC %s %s: ts=%s nonce=%s sig=%s",
        request.method,
        request.url.path,
        ts_raw,
        nonce or "—",
        _sig8(sig),
    )

    if not ts_raw or not sig:
        logger.warning(
            "HMAC reject (%s): нет заголовка(ов) X-Timestamp/X-Signature (ts=%s sig=%s)",
            request.url.path, ts_raw, _sig8(sig),
        )
        raise _REJECT

    try:
        ts = int(ts_raw)
    except ValueError:
        logger.warning("HMAC reject (%s): X-Timestamp не число: %r", request.url.path, ts_raw)
        raise _REJECT

    skew = time.time() - ts
    if abs(skew) > _WINDOW_SECONDS:
        logger.warning(
            "HMAC reject (%s): часы разошлись на %+.1f с (окно ±%d). "
            "Клиент шлёт ts по своим часам? Синхронизируй через GET /search/time.",
            request.url.path, skew, _WINDOW_SECONDS,
        )
        raise _REJECT

    signed = f"{ts}:{nonce}" if nonce else str(ts)
    expected = hmac.new(
        settings.MOBILE_HMAC_SECRET.encode(),
        signed.encode(),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected, sig):
        # Самая частая причина 401. В warning идёт только то, что клиент и так
        # знает про себя: строка, которую он подписывал, и префикс его же
        # подписи — этого хватает, чтобы отличить несовпадение секрета от
        # рассинхрона формата подписи (напр. клиент шлёт nonce, а сервер старой
        # сборки его не учитывает — и наоборот).
        #
        # А вот ожидаемая подпись и длина секрета — под DEBUG (NEC-476).
        # Через LoggingIntegration(level=WARNING) warning уезжает в GlitchTip
        # breadcrumb'ом, и правильные 8 hex-символов там превращаются в оракул
        # «а верная ли подпись у моего ts» для всякого, кто дотянулся до логов.
        # Ключ по ним не восстановить, но и подсказка эта не нужна: локальная
        # отладка включает DEBUG и видит обе половины.
        logger.warning(
            "HMAC reject (%s): подпись не совпала. signed=%r nonce=%s got=%s",
            request.url.path, signed, nonce or "—", _sig8(sig),
        )
        logger.debug(
            "HMAC reject (%s): expected=%s (secret_len=%d)",
            request.url.path, _sig8(expected), len(settings.MOBILE_HMAC_SECRET),
        )
        raise _REJECT

    nonce_key = f"hmac_nonce:{sig}"
    if await redis.get(nonce_key):
        logger.warning(
            "HMAC reject (%s): replay — подпись уже использовалась (nonce=%s).",
            request.url.path, nonce or "—",
        )
        raise _REJECT

    await redis.set(nonce_key, "1", ex=_NONCE_TTL)
