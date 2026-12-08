
import asyncpg

from app.exceptions import CityExists
from app.models import CityCreate

# Все читающие запросы отдают центр как lat/lon (geography → geometry → ST_Y/ST_X),
# чтобы модель CityResponse не знала про WKB-представление PostGIS.
_SELECT = """
    SELECT id, name, region, fias_id,
           ST_Y(center::geometry)::float8 AS lat,
           ST_X(center::geometry)::float8 AS lon,
           sort_weight
    FROM mydb.cities
"""

# center собирается из пары lat/lon: если хоть одна NULL — центр NULL.
_CENTER_EXPR = (
    "CASE WHEN {lat}::float8 IS NULL OR {lon}::float8 IS NULL THEN NULL "
    "ELSE ST_SetSRID(ST_MakePoint({lon}, {lat}), 4326)::geography END"
)


class CityRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    def _raise_conflict(self, err: asyncpg.UniqueViolationError, city: CityCreate):
        if err.constraint_name == "uq_cities_fias_id":
            raise CityExists(f"Город с fias_id '{city.fias_id}' уже существует")
        raise CityExists(f"Город '{city.name}' уже существует")

    async def create(self, city: CityCreate) -> dict:
        query = f"""
            INSERT INTO mydb.cities (name, region, fias_id, center, sort_weight)
            VALUES ($1, $2, $3::uuid,
                    {_CENTER_EXPR.format(lat="$4", lon="$5")},
                    $6)
            RETURNING id, name, region, fias_id,
                      ST_Y(center::geometry)::float8 AS lat,
                      ST_X(center::geometry)::float8 AS lon,
                      sort_weight
        """
        try:
            row = await self.pool.fetchrow(
                query, city.name, city.region,
                str(city.fias_id) if city.fias_id else None,
                city.lat, city.lon, city.sort_weight,
            )
            return dict(row)
        except asyncpg.UniqueViolationError as e:
            self._raise_conflict(e, city)

    async def update(self, city_id: int, city: CityCreate) -> dict | None:
        query = f"""
            UPDATE mydb.cities
            SET name        = $2,
                region      = $3,
                fias_id     = $4::uuid,
                center      = {_CENTER_EXPR.format(lat="$5", lon="$6")},
                sort_weight = $7
            WHERE id = $1
            RETURNING id, name, region, fias_id,
                      ST_Y(center::geometry)::float8 AS lat,
                      ST_X(center::geometry)::float8 AS lon,
                      sort_weight
        """
        try:
            row = await self.pool.fetchrow(
                query, city_id, city.name, city.region,
                str(city.fias_id) if city.fias_id else None,
                city.lat, city.lon, city.sort_weight,
            )
            return dict(row) if row else None
        except asyncpg.UniqueViolationError as e:
            self._raise_conflict(e, city)

    async def delete(self, city_id: int) -> bool:
        query = "DELETE FROM mydb.cities WHERE id = $1"
        result = await self.pool.execute(query, city_id)
        # result is like "DELETE 1" or "DELETE 0"
        return result != "DELETE 0"

    async def get_all(self) -> list[dict]:
        query = f"{_SELECT} ORDER BY sort_weight DESC, name"
        rows = await self.pool.fetch(query)
        return [dict(row) for row in rows]

    async def get_by_id(self, city_id: int) -> dict | None:
        row = await self.pool.fetchrow(f"{_SELECT} WHERE id = $1", city_id)
        return dict(row) if row else None

    async def get_by_name(self, city_name: str) -> dict | None:
        if not city_name:
            return None
        row = await self.pool.fetchrow(f"{_SELECT} WHERE name ILIKE $1", city_name)
        return dict(row) if row else None

    async def get_by_point(self, lat: float, lon: float) -> dict | None:
        """Город, ближайший к точке (mydb.city_id_for_point) — та же логика,
        что и для вывода city_id филиалов из координат."""
        query = f"""
            {_SELECT}
            WHERE id = mydb.city_id_for_point(
                ST_SetSRID(ST_MakePoint($2::float8, $1::float8), 4326)::geography
            )
        """
        row = await self.pool.fetchrow(query, lat, lon)
        return dict(row) if row else None
