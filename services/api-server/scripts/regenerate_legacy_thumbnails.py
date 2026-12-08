"""Перегенерация исторических превью `_thumb.webp` (200px) в текущие `_thumb<N>.webp`.

Зачем. Размер превью вошёл в ключ объекта (`app/clients/s3.py:_thumb_suffix`)
позже, чем появились первые загрузки, поэтому в бакете остались превью со старым
именем без размера — это ровно 200px. Они не «сломаны», но мелки: карточка
проекта на DPR-3 растягивает 200px на всю ширину экрана. Строки в БД при этом
ссылаются на старый объект, и сам по себе он никогда не обновится — ключи
контент-адресные, повторная заливка того же файла попадает в кеш
(`_cached_upload`) и просто возвращает то, что уже лежит.

Что делает. Для каждой строки берёт ОРИГИНАЛ (не старое превью — пересжимать
превью из превью значит терять дважды), генерирует WebP нужной стороны теми же
параметрами, что и боевой путь (`make_thumbnail_webp`, q82/method6), кладёт
рядом с оригиналом под каноническим ключом `<оригинал без расширения>_thumb<N>.webp`
и переписывает ссылку в БД.

Старый объект НЕ удаляется. Ключи контент-адресные, поэтому на один объект могут
ссылаться несколько строк, и удаление на месте — известный способ выбить картинку
у соседа; уборка сирот отдельная и уже есть — `scripts/cleanup_orphan_media.py`.

Идемпотентность. Если канонический объект уже в бакете, байты не трогаются —
только чинится ссылка в БД. Прерванный посреди работы запуск можно просто
повторить.

Порядок «сначала S3, потом БД» намеренный: ссылка переписывается лишь после
того, как объект реально лежит. Обратный порядок на сбое заливки оставил бы в
БД ссылку в никуда, а это хуже, чем мелкое превью.

Typesense скрипт не трогает: превью лежат в документах (`thumbnail_url`,
`avatar_thumbnail`, `logo_thumbnail`), поэтому после `--apply` нужен reindex —
скрипт печатает готовую команду для затронутых коллекций.

Куда подключается. По умолчанию — в ПРОД-базу (порт 6533, SSH-туннель на
localhost), потому что чинить надо именно её: в dev-бакете у большей части строк
нет оригиналов. Порт из конфига (`DB_PORT`) — dev-контейнер, и он тут не
используется; другая база задаётся через `--dsn`.

База и бакет настраиваются независимо, поэтому перед работой проверяется, что
ссылки в базе ведут в тот бакет, что в конфиге, — иначе прогон отказывается
стартовать. Сочетание «прод-база + dev-бакет» получается одной забытой
переменной окружения и при `--apply` способно записать в прод ссылки на dev.

Бакет задаётся флагом `--bucket`, а не только переменной окружения: в конфиге
по умолчанию dev-бакет, а `ENV=... S3_BUCKET=... команда` — синтаксис sh, и в
PowerShell (где этот скрипт и запускают) он не работает вовсе. Флаг разбирается
до импорта конфига и уходит в окружение, поэтому штатные валидаторы Settings
срабатывают как обычно — см. `_preapply_bucket_argv`.

Колонку с оригиналом скрипт не трогает ни при каких условиях: единственный
UPDATE пишет в колонку превью, а совпадение имён колонок ловится assert'ом при
импорте модуля.

Использование:
    # dry-run по прод-базе и прод-бакету
    uv run python -m scripts.regenerate_legacy_thumbnails --bucket blagoustroymedia
    uv run python -m scripts.regenerate_legacy_thumbnails --bucket blagoustroymedia --apply

    uv run python -m scripts.regenerate_legacy_thumbnails                  # бакет из конфига
    uv run python -m scripts.regenerate_legacy_thumbnails --apply
    uv run python -m scripts.regenerate_legacy_thumbnails --table mydb.project_images
    uv run python -m scripts.regenerate_legacy_thumbnails --apply --limit 50
    uv run python -m scripts.regenerate_legacy_thumbnails --apply --all-nonstandard

    # другая база (напр. dev-контейнер на 6532)
    uv run python -m scripts.regenerate_legacy_thumbnails --dsn postgresql://...
"""
import argparse
import asyncio
import os
import sys
from dataclasses import dataclass, field

import asyncpg

# Боевой бакет. Значение дублирует конфиг намеренно: разбор --bucket обязан
# случиться ДО импорта app.config (см. _preapply_bucket_argv), а импортировать
# оттуда константу — значит собрать Settings раньше, чем флаг подействует.
_PROD_BUCKET = "blagoustroymedia"


def _preapply_bucket_argv() -> None:
    """Превратить --bucket в переменные окружения до импорта конфига.

    S3_BUCKET читается валидаторами Settings в момент импорта, поэтому присвоить
    settings.S3_BUCKET после разбора аргументов поздно — парная проверка
    «боевой бакет только при ENV=production» уже не отработает, и флаг тихо
    обошёл бы ровно тот предохранитель, ради которого он заведён. Здесь argv
    читается руками, значение уходит в окружение, и настоящие валидаторы
    срабатывают как обычно.

    ENV=production поднимается вместе с боевым бакетом не для красоты:
    validate_non_prod_s3_bucket иначе откажется стартовать, и это правильно —
    у не-прода нет причин писать в боевое хранилище. Скрипт же прод-инструмент
    по назначению (база у него прод по умолчанию), так что пара честная.

    argparse флаг всё равно объявляет — иначе он упадёт на неизвестном аргументе,
    да и --help должен о нём знать.
    """
    bucket = None
    for i, arg in enumerate(sys.argv[1:]):
        if arg == "--bucket":
            bucket = sys.argv[i + 2] if i + 2 < len(sys.argv) else None
        elif arg.startswith("--bucket="):
            bucket = arg.split("=", 1)[1]
    if not bucket:
        return
    os.environ["S3_BUCKET"] = bucket
    if bucket.strip().lower() == _PROD_BUCKET:
        os.environ["ENV"] = "production"


_preapply_bucket_argv()

from app.clients import s3  # noqa: E402
from app.config import settings  # noqa: E402
from app.services.projects import _PROJECT_IMAGE_THUMB_SIZE  # noqa: E402
from app.utils.image_processing import make_thumbnail_webp  # noqa: E402

# Размер превью по умолчанию — тот же, что у боевых загрузок.
_DEFAULT_SIZE = s3._THUMB_SIZE

# Порт прод-базы (SSH-туннель на localhost). Скрипт разовый и нужен именно на
# проде: в dev-бакете половина оригиналов отсутствует, чинить там нечего.
# Порт из конфига (DB_PORT) — это dev-контейнер, поэтому берём не его.
_PROD_DB_PORT = 6533


def default_dsn() -> str:
    """DSN прод-базы: креды из конфига, порт — туннеля."""
    return settings.database_dsn.replace(f":{settings.DB_PORT}/", f":{_PROD_DB_PORT}/")


@dataclass(frozen=True)
class Target:
    """Одна колонка с превью: откуда брать оригинал и какой размер нужен."""
    table: str            # schema.table
    source_col: str       # колонка с оригиналом
    thumb_col: str        # колонка с превью
    size: int = _DEFAULT_SIZE
    id_col: str = "id"
    where: str = ""       # доп. условие (например, только картинки)
    collection: str = ""  # коллекция Typesense, если превью попадает в документ


# Порядок — по убыванию влияния на экран. Размеры не выдуманы: они взяты из тех
# же констант, которыми пользуется боевая загрузка, чтобы перегенерация не
# разъехалась с ней при следующей правке.
TARGETS: list[Target] = [
    # Карточка проекта показывается крупно на DPR-3 — у неё свой размер.
    Target("mydb.project_images", "image_url", "thumbnail_url",
           _PROJECT_IMAGE_THUMB_SIZE, collection="projects"),
    Target("mydb.product_images", "image_url", "thumbnail_url",
           collection="products"),
    Target("mydb.article_images", "image_url", "thumbnail_url",
           collection="articles"),
    Target("mydb.categories", "image_url", "thumbnail_url",
           collection="catalog"),
    Target("mydb.companies", "logo", "logo_thumbnail",
           collection="companies"),
    Target("mydb.specialists", "avatar", "avatar_thumbnail",
           collection="specialists"),
    Target("mydb.rooms", "image_url", "thumbnail_url"),
    # У планов исходником может быть PDF — из него PIL превью не соберёт.
    Target("mydb.project_plans", "file_url", "thumbnail_url",
           where="content_type LIKE 'image/%'"),
    Target("ai.photo_styles", "image_url", "thumbnail_url"),
    Target("ai.building_types", "image_url", "thumbnail_url"),
    Target("ai.photo_generation_presets", "image_url", "thumbnail_url"),
    Target("ai.photo_generation_project_placeholders", "image_url", "thumbnail_url"),
    Target("customer.generated_photos", "image_url", "thumbnail_url"),
    Target("support.media", "url", "thumbnail_url"),
    Target("support.app_feedback_media", "url", "thumbnail_url"),
]


@dataclass
class Stats:
    """Счётчики одного таргета. Каждая строка попадает ровно в одну корзину."""
    rebuilt: int = 0       # превью сгенерировано и залито
    relinked: int = 0      # объект уже был в бакете — починена только ссылка
    already_ok: int = 0    # ссылка уже каноническая
    missing: int = 0       # оригинала нет в бакете
    external: int = 0      # оригинал не в нашем бакете
    failed: int = 0        # ошибка обработки
    errors: list[str] = field(default_factory=list)

    @property
    def touched(self) -> int:
        return self.rebuilt + self.relinked


def keys_for(source_url: str, size: int) -> tuple[str, str] | None:
    """(ключ оригинала, ключ превью) или None, если ссылка не из нашего бакета.

    Разбор строгий — только точный префикс `S3_PUBLIC_BASE/`, без запасного
    поиска `/<бакет>/` внутри строки, как в `s3._key_from_url`. Иначе ссылка на
    другой бакет распарсилась бы во что-то похожее на ключ, и превью ушло бы не
    туда. Формула ключа превью повторяет `_cached_upload`: `<папка>/<file_id>`
    плюс суффикс размера.
    """
    prefix = settings.S3_PUBLIC_BASE + "/"
    if not source_url.startswith(prefix):
        return None
    key = source_url[len(prefix):]
    if "/" not in key:
        return None
    base, dot, _ext = key.rpartition(".")
    thumb_key = (base if dot else key) + s3._thumb_suffix(size)
    # Страховка от записи поверх оригинала. Сойтись ключи не могут — суффикс
    # добавляется всегда, — но цена проверки нулевая, а цена ошибки в том, что
    # оригинал будет затёрт превью, и восстановить его будет неоткуда.
    if thumb_key == key:
        return None
    return key, thumb_key


# Инвариант: колонка оригинала и колонка превью — всегда разные. Скрипт пишет
# только в thumb_col, и совпадение имён означало бы, что UPDATE затирает ссылку
# на оригинал. Проверяется при импорте, чтобы опечатка в TARGETS не доехала до
# прода в виде потерянных ссылок.
for _t in TARGETS:
    assert _t.source_col != _t.thumb_col, f"{_t.table}: превью и оригинал в одной колонке"


def selection_where(t: Target, all_nonstandard: bool) -> str:
    """Условие выборки строк, которым нужна перегенерация.

    Легаси — превью без размера в имени. С --all-nonstandard забираем заодно
    всё, что просто не лежит рядом с оригиналом: так в выборку попадают аватары
    специалистов, где превью — отдельный файл, загруженный клиентом.
    """
    cond = (f"{t.thumb_col} NOT LIKE '%\\_thumb{t.size}.webp'"
            if all_nonstandard else
            f"{t.thumb_col} LIKE '%\\_thumb.webp'")
    where = [f"{t.source_col} IS NOT NULL", f"{t.thumb_col} IS NOT NULL", cond]
    if t.where:
        where.append(t.where)
    return " AND ".join(where)


async def preflight_bucket(conn: asyncpg.Connection, targets: list[Target],
                           all_nonstandard: bool) -> list[str]:
    """Проверить, что ссылки в БД ведут в тот бакет, что настроен в конфиге.

    База и бакет задаются независимо (DSN — аргументом, бакет — из ENV/секретов),
    поэтому сочетание «прод-база + dev-бакет» получается одной забытой
    переменной. Само по себе оно не разрушительно (чужие ссылки посчитаются
    внешними), но означает прогон вхолостую, а при обратном сочетании — риск
    записать в прод-базу ссылку на dev-бакет. Дешевле отказаться на входе.

    Смотрим ровно на те строки, которые скрипт возьмёт в работу. По таблице
    целиком проверять нельзя: в `product_images.image_url` часть ссылок ведёт на
    сайты поставщиков, и выборка из всей таблицы упиралась бы в них, объявляя
    несовпадение бакета там, где его нет.
    """
    problems = []
    prefix = settings.S3_PUBLIC_BASE + "/"
    for t in targets:
        rows = await conn.fetch(
            f"SELECT {t.source_col} AS source FROM {t.table} "
            f"WHERE {selection_where(t, all_nonstandard)} LIMIT 200")
        if not rows:
            continue
        if any(r["source"].startswith(prefix) for r in rows):
            continue
        seen = sorted({r["source"].split("/")[3] if r["source"].count("/") > 3
                       else r["source"][:40] for r in rows})[:3]
        problems.append(f"  {t.table}.{t.source_col}: {len(rows)} строк к обработке, "
                        f"ни одной в {settings.S3_BUCKET}; встречаются: {', '.join(seen)}")
    return problems


async def _fetch_source(key: str) -> bytes | None:
    """Байты оригинала из бакета. None — объекта нет."""
    c = s3._get_client()
    try:
        obj = await c.get_object(Bucket=settings.S3_BUCKET, Key=key)
        return await obj["Body"].read()
    except Exception as e:
        if "NoSuchKey" in str(e) or "404" in str(e):
            return None
        raise


async def process_row(
    row: asyncpg.Record, t: Target, apply: bool, sem: asyncio.Semaphore,
) -> tuple[str, str | None, str | None]:
    """Обработать одну строку.

    Возвращает (исход, новый_url, текст_ошибки). Исход — имя поля Stats.
    """
    source_url = row["source"]
    current = row["thumb"]
    parsed = keys_for(source_url, t.size)
    if parsed is None:
        return "external", None, None
    source_key, thumb_key = parsed

    new_url = f"{settings.S3_PUBLIC_BASE}/{thumb_key}"
    if current == new_url:
        return "already_ok", None, None

    async with sem:
        try:
            # Объект уже мог быть создан прошлым запуском или соседней строкой,
            # ссылающейся на тот же оригинал, — тогда чиним только ссылку.
            if await s3._object_exists(thumb_key):
                return "relinked", new_url, None

            if not apply:
                # Оригинал проверяется HEAD'ом, а не скачиванием: в dry-run от
                # него нужен только факт существования, и исход выходит тот же
                # («rebuilt» / «missing»). Раньше здесь качались байты, и разведка
                # по проду стоила столько же трафика, сколько сама работа: 4.5k
                # оригиналов, несколько гигабайт egress ради ответа «оригиналы на
                # месте», который потом всё равно перепроверит --apply.
                # Цена ровно одна: битый оригинал HEAD не отличит от целого, и
                # такая строка вскроется ошибкой уже на --apply, а не в разведке.
                if await s3._object_exists(source_key):
                    return "rebuilt", new_url, None
                return "missing", None, None

            data = await _fetch_source(source_key)
            if data is None:
                return "missing", None, None

            thumb = await asyncio.to_thread(make_thumbnail_webp, data, t.size)
            await s3._put(thumb_key, thumb, "image/webp")
            return "rebuilt", new_url, None
        except Exception as e:
            return "failed", None, f"{row['id']}: {type(e).__name__}: {e}"


async def process_target(
    conn: asyncpg.Connection, t: Target, apply: bool, limit: int | None,
    all_nonstandard: bool, concurrency: int,
) -> Stats:
    """Пройти один таргет целиком."""
    sql = (f"SELECT {t.id_col} AS id, {t.source_col} AS source, {t.thumb_col} AS thumb "
           f"FROM {t.table} WHERE {selection_where(t, all_nonstandard)} "
           f"ORDER BY {t.id_col}")
    if limit:
        sql += f" LIMIT {int(limit)}"

    rows = await conn.fetch(sql)
    st = Stats()
    if not rows:
        return st

    sem = asyncio.Semaphore(concurrency)
    results = await asyncio.gather(*(process_row(r, t, apply, sem) for r in rows))

    updates: list[tuple[str, object]] = []
    for row, (outcome, new_url, err) in zip(rows, results):
        setattr(st, outcome, getattr(st, outcome) + 1)
        if err:
            st.errors.append(err)
        if new_url and outcome in ("rebuilt", "relinked"):
            updates.append((new_url, row["id"]))

    if apply and updates:
        # Одной транзакцией на таргет: половина переписанных ссылок при обрыве
        # не страшна (запуск идемпотентен), но и дробить незачем.
        async with conn.transaction():
            await conn.executemany(
                f"UPDATE {t.table} SET {t.thumb_col} = $1 WHERE {t.id_col} = $2",
                updates)
    return st


async def run(apply: bool, only: str | None, limit: int | None,
              all_nonstandard: bool, concurrency: int, dsn: str | None,
              force: bool) -> None:
    dsn = dsn or default_dsn()
    targets = [t for t in TARGETS if only is None or t.table == only]
    if not targets:
        known = ", ".join(t.table for t in TARGETS)
        raise SystemExit(f"Неизвестная таблица: {only}\nДоступны: {known}")

    print(f"Режим:   {'ПРИМЕНЕНИЕ' if apply else 'dry-run (ничего не меняется)'}")
    print(f"Бакет:   {settings.S3_BUCKET}  ({settings.S3_PUBLIC_BASE})")
    print(f"База:    {dsn.rsplit('@', 1)[-1]}")
    print(f"Выборка: {'все неканонические превью' if all_nonstandard else 'легаси _thumb.webp'}")
    print()

    await s3.init_client()
    conn = await asyncpg.connect(dsn)
    total = Stats()
    collections: set[str] = set()
    try:
        problems = await preflight_bucket(conn, targets, all_nonstandard)
        if problems:
            print("Бакет в конфиге не совпадает со ссылками в базе:")
            print("\n".join(problems))
            if not force:
                raise SystemExit(
                    "\nПрогон бессмысленен, а при --apply способен записать в эту базу\n"
                    "ссылки на чужой бакет. Поднимите нужный ENV/S3_BUCKET\n"
                    "(или --force, если понимаете, что делаете).")
            print("--force: продолжаем вопреки несовпадению.\n")

        for t in targets:
            st = await process_target(conn, t, apply, limit, all_nonstandard, concurrency)
            if st == Stats():
                continue
            bits = [f"перегенерировано {st.rebuilt}"]
            if st.relinked:
                bits.append(f"переставлена ссылка {st.relinked}")
            if st.already_ok:
                bits.append(f"уже ок {st.already_ok}")
            if st.missing:
                bits.append(f"нет оригинала {st.missing}")
            if st.external:
                bits.append(f"внешних {st.external}")
            if st.failed:
                bits.append(f"ОШИБОК {st.failed}")
            print(f"{t.table}.{t.thumb_col} -> _thumb{t.size}.webp: {', '.join(bits)}")
            for e in st.errors[:5]:
                print(f"    {e}")
            if len(st.errors) > 5:
                print(f"    ... ещё {len(st.errors) - 5}")

            for f_name in ("rebuilt", "relinked", "already_ok", "missing", "external", "failed"):
                setattr(total, f_name, getattr(total, f_name) + getattr(st, f_name))
            if st.touched and t.collection:
                collections.add(t.collection)
    finally:
        await conn.close()
        await s3.close_client()

    print()
    print(f"Итого: перегенерировано {total.rebuilt}, переставлено ссылок {total.relinked}, "
          f"уже ок {total.already_ok}, нет оригинала {total.missing}, ошибок {total.failed}")
    if not apply and total.touched:
        print(f"\nЭто dry-run. Повторите с --apply, чтобы записать {total.touched} строк.")
    if apply and collections:
        flags = " ".join(f"--{c}" for c in sorted(collections))
        print("\nПревью лежат в документах Typesense — нужен reindex:")
        print(f"    uv run python -m app.typesense.reindex {flags}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true",
                    help="залить превью и переписать ссылки (без флага — dry-run)")
    ap.add_argument("--table", default=None,
                    help="только одна таблица, напр. mydb.project_images")
    ap.add_argument("--limit", type=int, default=None,
                    help="не больше N строк на таблицу (для пробного прогона)")
    ap.add_argument("--all-nonstandard", action="store_true",
                    help="брать не только легаси, а любое превью не рядом с оригиналом "
                         "(ловит аватары специалистов — там превью грузит клиент)")
    ap.add_argument("--concurrency", type=int, default=8,
                    help="одновременных обработок (по умолчанию 8)")
    ap.add_argument("--dsn", default=None,
                    help=f"строка подключения к БД (по умолчанию прод, порт {_PROD_DB_PORT})")
    ap.add_argument("--bucket", default=None,
                    help=f"бакет S3 (по умолчанию из конфига); для {_PROD_BUCKET} "
                         "автоматически поднимается ENV=production")
    ap.add_argument("--force", action="store_true",
                    help="не отказываться, если бакет в конфиге не совпадает со ссылками в базе")
    a = ap.parse_args()
    asyncio.run(run(a.apply, a.table, a.limit, a.all_nonstandard, a.concurrency,
                    a.dsn, a.force))


if __name__ == "__main__":
    main()
