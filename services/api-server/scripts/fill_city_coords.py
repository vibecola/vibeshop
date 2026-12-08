"""
Заполняет идентичность и координаты городов (mydb.cities: fias_id, region,
center) через DaData и пересчитывает город у существующих филиалов
(mydb.company_branches.city_id). sort_weight скрипт НЕ трогает — он пересчитывается
отдельной задачей из активности приложения.

Требует применённых миграций 123 (center) и 124 (fias_id, region, sort_weight).

Как сопоставляются строки и города DaData:
  * запрос к DaData делается один раз на УНИКАЛЬНОЕ имя (count=15, гранулярность
    «город»), из ответа берутся только ТОЧНЫЕ совпадения data.city == name,
    дедуплицированные по city_fias_id;
  * если число точных вариантов совпало с числом строк этого имени в БД — строки
    заполняются один-к-одному (крупнейший город к строке с наибольшим id и т.д.,
    порядок не важен, все строки самодостаточны за счёт fias_id/region);
  * если не совпало (напр. «Красноармейск»: 3 варианта DaData на 2 строки, да ещё
    первым лезет ДНР) — строки НЕ трогаются, случай попадает в отчёт MISMATCH и
    разбирается руками. Лучше пустой город, чем неверный.

Идемпотентность: по умолчанию берутся строки без fias_id; уже привязанные
пропускаются. --force перезаливает все.

Запуск:
    uv run python scripts/fill_city_coords.py --audit    # только отчёт, без записи
    uv run python scripts/fill_city_coords.py --dry-run  # матчинг, но без записи
    uv run python scripts/fill_city_coords.py            # запись
    uv run python scripts/fill_city_coords.py --force     # перезалить все строки

Подключение к БД и ключ DaData берутся из app.config.settings (.env, *_FILE,
secrets/*.txt) — ровно как у самого сервиса.
"""

import argparse
import asyncio
import logging
import os
import sys
from collections import defaultdict
from pathlib import Path

import asyncpg
import httpx

# Запуск как `python scripts/fill_city_coords.py` кладёт в sys.path саму scripts/,
# а не корень сервиса — без этого `app` не импортируется.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("fill_city_coords")

_SUGGEST_URL = "https://suggestions.dadata.ru/suggestions/api/4_1/rs/suggest/address"
_TIMEOUT = 15.0
_CONCURRENCY = 2    # параллельных запросов к DaData
_REQUEST_DELAY = 0.25  # пауза после каждого запроса: троттлинг под rate limit DaData
_VARIANTS = 15      # сколько вариантов просить на одно имя

# Регионы «новых территорий» (2022) — пока не заводим (решение владельца). Их
# города выкидываются из вариантов DaData: это убирает лишние варианты у тёзок
# (Донецк, Северск, Артёмовск и т.п.) и делает их однозначными. Крым НЕ входит —
# он остаётся (Белогорск-Крым, Алупка). Чтобы вернуть — убрать регион из набора.
_NEW_TERRITORY = (
    "Донецкая Народная",
    "Луганская Народная",
    "Запорожская",
    "Херсонская",
)

# Ручной выбор для тёзок, которых DaData отдаёт больше, чем строк в справочнике,
# и все варианты — российские (новые территории уже отброшены). Ключ — имя из
# mydb.cities, значение — регионы (подстрока region_with_type) ровно по числу
# строк. Дефолт: самостоятельный/крупнейший город (тёзка внутри Москвы/СПб не
# нужна — её житель выберет «Москва»/«Санкт-Петербург»).
_OVERRIDES: dict[str, list[str]] = {
    "Белогорск":    ["Амурская обл", "респ Крым"],          # не Кемеровская
    "Троицк":       ["Челябинская обл"],                     # не г Москва
    "Павловск":     ["Воронежская обл"],                     # не г Санкт-Петербург
    "Зеленогорск":  ["Красноярский край"],                   # не г Санкт-Петербург
    "Октябрьский":  ["респ Башкортостан"],                   # не Рязанская
    "Ухта":         ["респ Коми"],                           # не Ленинградская
    "Майский":      ["Кабардино-Балкарская"],                # не Башкортостан
    "Алексеевка":   ["Белгородская обл"],                    # не Ленинградская
    "Комсомольск":  ["Ивановская обл"],                      # не Кемеровская
    "Спасск":       ["Пензенская обл"],                      # не Кемеровская
    "Никольское":   ["Ленинградская обл"],                   # город Тосненского р-на
    "Новая Ладога": ["Ленинградская обл"],

    # Прод-строки: имя одно, DaData на него отдаёт 2+ города (тёзки) — берём
    # крупнейший/значимый. Одна подстрока = одна строка справочника в проде.
    # (На локальной базе у этих имён несколько строк — там раскладка иная.)
    "Берёзовский":    ["Свердловская обл"],                  # не Кемеровская
    "Благовещенск":   ["Амурская обл"],                      # обл. центр, не Башкортостан
    "Гурьевск":       ["Кемеровская"],                       # не Калининградская
    "Железногорск":   ["Курская обл"],                       # не Красноярский ЗАТО
    "Заречный":       ["Пензенская обл"],                    # ЗАТО, не Свердловская
    "Киров":          ["Кировская обл"],                     # обл. центр, не Калужская
    "Кировск":        ["Мурманская обл"],                    # Хибины, не Ленинградская
    "Красноармейск":  ["Московская обл"],                    # не Саратовская
    "Краснознаменск": ["Московская обл"],                    # ЗАТО, не Калининградская
    "Краснослободск": ["Волгоградская обл"],                 # не Мордовия
    "Мирный":         ["Саха"],                              # алмазы, не Архангельская ЗАТО
    "Михайловск":     ["Ставроп"],                           # не Свердловская
    "Никольск":       ["Пензенская обл"],                    # не Вологодская
    "Озёрск":         ["Челябинская обл"],                   # ЗАТО, не Калининградская
    "Приморск":       ["Ленинградская обл"],                 # порт, не Калининградская
    "Радужный":       ["Ханты-Мансийский"],                  # ХМАО, не Владимирская
    "Советск":        ["Калининградская обл"],               # не Кировская/Тульская
    "Фокино":         ["Приморский край"],                   # ЗАТО, не Брянская
}

# Строки, которые в ФИАС не «города», а посёлки/иное имя — DaData не отдаёт их на
# city-bound, поэтому заданы явно. Значения (fias_id, регион, lat, lon) сверены
# вручную запросом к DaData. Для посёлков fias_id — это settlement_fias_id.
_HARDCODED: dict[str, tuple[str, str, float, float]] = {
    "Алупка":      ("daa6815b-0cf0-44c7-981c-84d72d51f2b1", "респ Крым",       44.4164386, 34.0445741),
    "Урус-Мартан": ("eb208b95-1f50-4290-a9c9-46909aea49a0", "Чеченская респ",  43.120175,  45.539276),
    "Ростов":      ("ab242d02-4d6c-4a1a-a9ce-ed9db691fc31", "Ярославская обл", 57.2050397, 39.4378513),

    # Новые территории. В справочнике заведены как отдельные строки с суффиксом
    # региона в самом имени («Донецк (ДНР)»), поэтому DaData по имени их не находит
    # (city там «Донецк»), а фильтр _NEW_TERRITORY отбросил бы варианты. Значения
    # (fias_id города, регион, lat, lon) взяты из DaData по «Донецк»/«Луганск»/«Мариуполь».
    "Донецк (ДНР)":  ("5f492efc-feef-4888-ba7e-e7d16928f800", "Донецкая Народная респ",  48.0159873, 37.8030908),
    "Луганск (ЛНР)": ("d72036b5-a40b-4c01-8c14-0837cf19f536", "Луганская Народная респ", 48.5739216, 39.3080086),
    "Мариуполь":     ("6c66b00d-e338-4990-a84e-99e650ff7838", "Донецкая Народная респ",  47.096703,  37.54144),
}


def _norm(s: str) -> str:
    """Ключ сравнения имён: ё→е и регистронезависимо.

    В справочнике имена с «ё» («Артём»), а DaData отдаёт city через «е»
    («Артем») — без нормализации точное совпадение не находится.
    """
    return s.strip().replace("ё", "е").replace("Ё", "Е").casefold()


class CityVariant:
    """Один город из DaData, прошедший точный фильтр по имени."""

    __slots__ = ("fias_id", "region", "lat", "lon")

    def __init__(self, fias_id, region, lat, lon):
        self.fias_id = fias_id
        self.region = region
        self.lat = lat
        self.lon = lon


async def _fetch_variants(
    client: httpx.AsyncClient, sem: asyncio.Semaphore, name: str
) -> list[CityVariant]:
    """Точные города с именем `name` из DaData, дедуп по fias_id."""
    payload = {
        "query": name,
        "count": _VARIANTS,
        "from_bound": {"value": "city"},
        "to_bound": {"value": "city"},
        "locations": [{"country": "Россия"}],
    }
    async with sem:
        try:
            resp = await client.post(_SUGGEST_URL, json=payload)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            log.error(f"DaData error | city={name!r} | {exc}")
            return []
        finally:
            # держим общий темп ниже rate limit DaData (всплеск режется 429)
            await asyncio.sleep(_REQUEST_DELAY)

    by_fias: dict[str, CityVariant] = {}
    for s in resp.json().get("suggestions", []):
        d = s.get("data") or {}
        # Точное совпадение именно города — отсекаем «Кирово-Чепецк» для «Киров»
        # и уровни выше/ниже города (район, поселение с похожим именем).
        if _norm(d.get("city") or "") != _norm(name):
            continue
        fias = d.get("city_fias_id")
        lat, lon = d.get("geo_lat"), d.get("geo_lon")
        if not fias or not lat or not lon:
            continue
        region = d.get("region_with_type") or ""
        if any(nt in region for nt in _NEW_TERRITORY):
            continue  # новые территории пока не заводим
        by_fias[fias] = CityVariant(
            fias_id=fias,
            region=region or None,
            lat=float(lat),
            lon=float(lon),
        )
    # Порядок стабилизируем по региону — при оверрайде выбор идёт по нему, не по позиции.
    return sorted(by_fias.values(), key=lambda v: v.region or "")


def _pick_by_regions(variants: list["CityVariant"], regions: list[str]) -> list["CityVariant"] | None:
    """По одному варианту на каждую подстроку региона (без повторов). None, если не хватило."""
    remaining = list(variants)
    picked: list[CityVariant] = []
    for substr in regions:
        match = next((v for v in remaining if v.region and substr in v.region), None)
        if match is None:
            return None
        picked.append(match)
        remaining.remove(match)
    return picked


async def main() -> int:
    parser = argparse.ArgumentParser(description="Заполнить идентичность и координаты городов через DaData")
    parser.add_argument("--audit", action="store_true", help="только отчёт по сопоставлению, без записи")
    parser.add_argument("--dry-run", action="store_true", help="матчинг без записи в БД")
    parser.add_argument("--force", action="store_true", help="перезалить все строки, включая уже привязанные")
    args = parser.parse_args()
    read_only = args.audit or args.dry_run

    api_key = os.environ.get("DADATA_API_KEY", "").strip()
    if not api_key and os.environ.get("DADATA_API_KEY_FILE"):
        api_key = Path(os.environ["DADATA_API_KEY_FILE"]).read_text(encoding="utf-8").strip()
    if not api_key:
        secret_file = Path(__file__).resolve().parents[3] / "secrets" / "dadata_api_key.txt"
        if secret_file.is_file():
            api_key = secret_file.read_text(encoding="utf-8").strip()
    if not api_key:
        log.error("DADATA_API_KEY не задан")
        return 1

    log.info(f"БД: {settings.DB_HOST}:{settings.DB_PORT}/{settings.DB_NAME}")
    pool = await asyncpg.create_pool(
        user=None,
        password=None,
        database=None,
        host=None,
        port=6533,
        min_size=1,
        max_size=4,
    )

    try:
        missing = await _missing_columns(pool)
        if missing:
            log.error(
                f"В mydb.cities нет колонок {missing} — сначала примените "
                "migrations/123_*.sql и 124_city_identity.sql"
            )
            return 1

        where = "" if args.force else "WHERE fias_id IS NULL"
        rows = await pool.fetch(f"SELECT id, name FROM mydb.cities {where} ORDER BY name, id")
        if not rows:
            log.info("Все города уже с идентичностью — нечего делать (--force чтобы перезалить)")
        else:
            await _process(pool, api_key, rows, read_only)

        if not read_only:
            await _recompute_branches(pool)
    finally:
        await pool.close()

    return 0


async def _missing_columns(pool) -> list[str]:
    have = {
        r["column_name"]
        for r in await pool.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema='mydb' AND table_name='cities'"
        )
    }
    return [c for c in ("center", "fias_id", "region", "sort_weight") if c not in have]


async def _process(pool, api_key: str, rows, read_only: bool) -> None:
    # Строки одного имени — вместе; заполняем по убыванию id, чтобы порядок был
    # стабильным между прогонами (сам по себе он не значим — строки различает fias).
    rows_by_name: dict[str, list] = defaultdict(list)
    for r in rows:
        rows_by_name[r["name"]].append(r)
    for lst in rows_by_name.values():
        lst.sort(key=lambda r: r["id"], reverse=True)

    log.info(f"Строк к обработке: {len(rows)} | уникальных имён: {len(rows_by_name)}")

    sem = asyncio.Semaphore(_CONCURRENCY)
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Token {api_key}",
    }
    names = list(rows_by_name)
    async with httpx.AsyncClient(timeout=_TIMEOUT, headers=headers) as client:
        variants_list = await asyncio.gather(
            *(_fetch_variants(client, sem, n) for n in names)
        )
    variants_by_name = dict(zip(names, variants_list))

    updates: list[tuple] = []
    not_found: list[str] = []
    mismatch: list[str] = []

    for name, city_rows in rows_by_name.items():
        if name in _HARDCODED:
            fias, region, lat, lon = _HARDCODED[name]
            updates.append((city_rows[0]["id"], fias, region, lon, lat))
            continue

        variants = variants_by_name[name]
        if not variants:
            not_found.append(f"{name!r} (строк: {len(city_rows)})")
            continue

        if name in _OVERRIDES:
            chosen = _pick_by_regions(variants, _OVERRIDES[name])
            if chosen is None:
                got = ", ".join(v.region for v in variants)
                mismatch.append(f"{name!r}: оверрайд {_OVERRIDES[name]} не сошёлся с [{got}]")
                continue
            picked = chosen
        elif len(variants) != len(city_rows):
            regions = ", ".join(f"{v.region}" for v in variants)
            mismatch.append(
                f"{name!r}: строк {len(city_rows)}, вариантов DaData {len(variants)} [{regions}]"
            )
            continue
        else:
            picked = variants

        for row, v in zip(city_rows, picked):
            updates.append((row["id"], v.fias_id, v.region, v.lon, v.lat))

    log.info(f"Сопоставлено 1:1 — строк: {len(updates)}")
    if not_found:
        log.warning(f"NOT FOUND — имён: {len(not_found)}")
        for x in not_found:
            log.warning(f"  NOT FOUND  | {x}")
    if mismatch:
        log.warning(f"MISMATCH (разбор руками) — имён: {len(mismatch)}")
        for x in mismatch:
            log.warning(f"  MISMATCH   | {x}")

    if read_only:
        log.info("read-only режим: в БД ничего не записано")
        return

    await pool.executemany(
        """
        UPDATE mydb.cities
        SET fias_id = $2::uuid,
            region  = $3,
            center  = ST_SetSRID(ST_MakePoint($4::float8, $5::float8), 4326)::geography
        WHERE id = $1
        """,
        updates,
    )
    log.info(f"Обновлено строк: {len(updates)}")


async def _recompute_branches(pool) -> None:
    """Пересчитать город у филиалов — координаты городов появились/изменились."""
    touched = await pool.fetchval(
        """
        WITH upd AS (
            UPDATE mydb.company_branches
            SET city_id = mydb.city_id_for_point(address_geo)
            WHERE address_geo IS NOT NULL
            RETURNING 1
        )
        SELECT COUNT(*) FROM upd
        """
    )
    orphans = await pool.fetchval(
        "SELECT COUNT(*) FROM mydb.company_branches WHERE address_geo IS NULL"
    )
    cityless = await pool.fetchval(
        "SELECT COUNT(*) FROM mydb.company_branches "
        "WHERE address_geo IS NOT NULL AND city_id IS NULL"
    )
    log.info(f"Филиалов пересчитано: {touched}")
    log.info(f"Филиалов вне всех городов (трасса/СНТ): {cityless}")
    if orphans:
        log.warning(f"Филиалов без координат (не участвуют в гео-выдаче): {orphans}")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
