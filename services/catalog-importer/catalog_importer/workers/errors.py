class RetriableError(Exception):
    """Транзитивная ошибка: оставить сообщение в pending, не XACK-ать."""


class BusinessError(Exception):
    """Бизнес-ошибка от api-server (4xx). Ретраить нет смысла."""


class JobCancelledError(Exception):
    """Воркер обнаружил Redis-флаг отмены между батчами."""


class ImageSourceError(ValueError):
    """Фото поставщика не взять: 404, не картинка, слишком большое, адрес во
    внутреннюю сеть. Это данные фида, а не сбой импортёра: задача помечается
    failed, импорт заканчивается `done_with_warnings`, а в GlitchTip такой
    отказ не идёт — иначе каждая битая ссылка поставщика была событием."""
