import json

from app.config import settings
from app.exceptions import CityNotFound
from app.models import CityCreate
from app.redis import SafeRedis
from app.repositories.cities import CityRepository
from app.utils.logging import get_logger

logger = get_logger("services.cities")


class CityService:
    def __init__(self, repository: CityRepository, redis: SafeRedis):
        self.repository = repository
        self.redis = redis

    # --- Cache helpers ---

    async def _invalidate_cache(self) -> None:
        await self.redis.delete(settings.CITIES_CACHE_KEY)
        logger.debug(f"Cache invalidated | key: {settings.CITIES_CACHE_KEY}")

    async def _get_all_cached(self) -> list[dict]:
        """Полный список городов через Redis.

        Список отдаётся целиком на каждый запрос, а в БД он стоит ~20 мс на одной
        только PostGIS-проекции центров (ST_Y/ST_X построчно). Города при этом
        правятся руками раз в месяц, поэтому держим готовый JSON в одном ключе.
        При недоступности Redis SafeRedis вернёт None и мы просто сходим в БД.
        """
        cached = await self.redis.get(settings.CITIES_CACHE_KEY)
        if cached is not None:
            logger.debug(f"Cache HIT | key: {settings.CITIES_CACHE_KEY}")
            return json.loads(cached)

        logger.debug(f"Cache MISS | key: {settings.CITIES_CACHE_KEY}")
        cities = await self.repository.get_all()

        # fias_id приходит из asyncpg как uuid.UUID, который json не сериализует;
        # default=str кладёт его строкой, а Pydantic на выходе всё равно приводит
        # обратно к UUID — поэтому HIT и MISS дают одинаковый ответ.
        await self.redis.set(
            settings.CITIES_CACHE_KEY,
            json.dumps(cities, ensure_ascii=False, default=str),
            ex=settings.CITIES_CACHE_TTL,
        )
        return cities

    # --- Public API ---

    async def add_city(self, city: CityCreate) -> dict:
        created = await self.repository.create(city)
        await self._invalidate_cache()
        return created

    async def remove_city(self, city_id: int) -> None:
        deleted = await self.repository.delete(city_id)
        if not deleted:
            raise CityNotFound(f"Город с id={city_id} не найден")
        await self._invalidate_cache()

    async def list_cities(self, city_name: str = None) -> dict:
        cities = await self._get_all_cached()
        lookup = city_name.strip().lower() if city_name else None
        current_city = next(
            (c for c in cities if c["name"].lower() == lookup), None
        ) if lookup else None
        if current_city is None:
            current_city = next(
                (c for c in cities if c["name"].lower() == "ростов-на-дону"), None
            )
        return {
            "current_city": current_city,
            "cities": cities,
        }

    async def update_city(self, city_id: int, city: CityCreate) -> dict:
        updated = await self.repository.update(city_id, city)
        if not updated:
            raise CityNotFound(f"Город с id={city_id} не найден")
        await self._invalidate_cache()
        return updated

    async def get_city(self, city_id: int) -> dict:
        city = await self.repository.get_by_id(city_id)
        if not city:
            raise CityNotFound(f"Город с id={city_id} не найден")
        return city

    async def resolve_by_location(self, lat: float, lon: float) -> dict | None:
        """Город по координатам пользователя, None — если рядом нет ни одного
        (за пределами отсечки city_id_for_point или координаты городов не заполнены)."""
        return await self.repository.get_by_point(lat, lon)
