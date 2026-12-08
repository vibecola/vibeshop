from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("services.common")


async def invalidate_all_filter_cache(redis) -> None:
    """Сбросить весь кэш фильтров категорий. Используется из различных сервисов."""
    keys = await redis.smembers(settings.FILTERS_KEYS_SET)
    if keys:
        await redis.delete(*keys, settings.FILTERS_KEYS_SET)
    else:
        await redis.delete(settings.FILTERS_KEYS_SET)
    logger.debug("Cache invalidated | all filter keys (shared)")
    