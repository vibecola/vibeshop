"""Файлы-сироты в S3: объекты бакета, на которые больше не ссылается БД (NEC-78).

Скан: пройти по всем текстовым/json/массивным колонкам всех схем БД, собрать
ссылки на наш S3-endpoint, пролистать бакет и сопоставить. Объект в известной
папке, на который нет ссылки и который старше суток, — сирота.

Главный риск — сопоставить не ту пару: локальную базу с боевым бакетом или
наоборот. Удаление по такой паре снесло бы всё, чего нет в «чужой» базе. Поэтому:

1. База и бакет берутся только из конфига приложения (Settings) — флагов
   --dsn/--bucket нет. Валидаторы Settings уже не дают взять боевой бакет вне
   ENV=production и dev-бакет в production.
2. Маркер привязки `_meta/db-binding.json` в бакете хранит отпечаток
   system_identifier кластера Postgres и имени базы. Идентификатор задаётся при
   initdb и не переезжает с pg_dump, поэтому локальная копия прод-базы не
   совпадёт с прод-бакетом, даже если все URL в ней боевые. Пишется один раз: --bind.
3. Сверка по содержимому: ссылок в БД на этот бакет больше, чем на любой другой;
   почти каждая ссылка находит объект; самый новый файл бакета не сильно новее
   самого нового, на который ссылается БД (устаревший дамп); сирот не больше
   доли от объектов.
4. Скан не пропускает таблиц молча: нечитаемая таблица — отказ. Исключение —
   catalog_import, закрытая от роли api_server намеренно (NEC-454).
5. Удаляется только внутри папок, которые пишет наш код; остальное в бакете
   (служебное, чужие префиксы) не трогается никогда.
6. Перед удалением ссылки перечитываются: ключи контентно-адресные, и заливка
   того же файла пропускает put — старый сирота может стать живым в любой
   момент, не обновив LastModified.
7. --apply только на бакете с версионированием; манифест удалённого хранит
   VersionId delete-marker'ов, --restore снимает их (пока живёт прежняя версия,
   см. scripts/setup_s3_lifecycle.py).

Любая непройденная проверка запрещает удаление; отчёт пишется всё равно.
К базе скрипт ходит только читать (сессия read-only).

Использование:
    uv run python -m scripts.cleanup_orphan_s3                        # dry-run: отчёт
    uv run python -m scripts.cleanup_orphan_s3 --bind                 # один раз: привязать бакет к базе
    uv run python -m scripts.cleanup_orphan_s3 --apply --expect 1234  # удалить (число из dry-run)
    uv run python -m scripts.cleanup_orphan_s3 --restore orphan-reports/deleted-<...>.jsonl

На проде — внутри работающего контейнера, с его окружением, секретами и ролью:
    docker compose exec api-server python -m scripts.cleanup_orphan_s3
    docker compose cp api-server:/app/orphan-reports ./orphan-reports
"""
import argparse
import asyncio
import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit

import aioboto3
import asyncpg
from botocore.exceptions import ClientError

from app.clients.s3 import key_stem
from app.config import settings

# Папки, которые пишет наш код (app/services/*, catalog-importer — products/imports).
# Удаление возможно только внутри них: всё прочее в бакете — служебный _meta/,
# чужие префиксы (например, архив WAL-G, если он делит бакет) — «неизвестное» и
# не удаляется, как бы ни выглядел скан БД.
_KNOWN_PREFIXES = (
    "app-feedback/", "articles/", "categories/", "companies/", "photo-generation/",
    "products/", "project-plans/", "projects/", "rooms/", "specialists/", "support/",
)
# Видео: HLS-сегменты в БД не перечислены (их имена придумывает транскодер),
# поэтому файлы под video-posts/{id}/ живы, пока жива строка video_posts.
_VIDEO_KEY_RE = re.compile(r"^video-posts/(\d+)/(.+)$")
_BINDING_KEY = "_meta/db-binding.json"
# Схемы, которые роль api_server не читает намеренно. Всё, что сюда попадает,
# пишет catalog-importer, и живая картинка товара к исходу суток уже лежит в
# mydb.product_images — окно GRACE это покрывает.
_EXCLUDED_SCHEMAS = frozenset({"catalog_import"})
_THUMB_RE = re.compile(r"_thumb\d*\.webp$")

GRACE = timedelta(hours=24)
MAX_ORPHAN_RATIO = 0.10
MAX_DANGLING_RATIO = 0.02
MAX_FRESHNESS_LAG = timedelta(days=7)
_DELETE_BATCH = 1000  # жёсткий предел DeleteObjects

# pg_catalog, а не information_schema: та молча показывает только таблицы, на
# которые у роли есть права, и нечитаемая таблица просто выпала бы из скана.
_COLUMNS_SQL = r"""
SELECT n.nspname AS schema, c.relname AS tbl, a.attname AS col,
       has_table_privilege(c.oid, 'SELECT') AS readable
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p') AND NOT c.relispartition
  AND n.nspname <> 'information_schema' AND n.nspname NOT LIKE 'pg\_%'
  AND a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = ''
  AND a.atttypid IN ('text'::regtype, 'varchar'::regtype, 'json'::regtype,
                     'jsonb'::regtype, 'text[]'::regtype, 'varchar[]'::regtype)
ORDER BY 1, 2, 3
"""
_IDENTITY_SQL = """
SELECT (SELECT system_identifier::text FROM pg_control_system()) AS system_identifier,
       current_database() AS database, current_user AS role
"""
_ALIVE_VIDEOS_SQL = "SELECT id FROM mydb.video_posts WHERE deleted_at IS NULL"


# --------------------------------------------------------------------------
# Чистая логика (тестируется без БД и S3)
# --------------------------------------------------------------------------

def stem_of(key: str) -> str:
    """Оригинал и его превью дают один стем (`products/<sha>`): ссылка на любой
    из них держит живыми оба.

    Обёртка над `app.clients.s3.key_stem`: правило про суффикс превью одно на
    весь код, и разъехаться двум его копиям нельзя — здесь по нему считаются
    сироты, а в удалении аккаунта по нему же решается, какой файл оставить.
    """
    return key_stem(key)


def url_patterns(endpoint: str) -> tuple[re.Pattern, re.Pattern]:
    """Ссылки на endpoint в обоих стилях: path (`host/bucket/key` — так пишет
    наш код) и virtual-hosted (`bucket.host/key` — мог попасть в текст руками)."""
    host = re.escape(urlsplit(endpoint).netloc or endpoint.strip("/"))
    key = r"""([^\s"'\\)<>?#]+)"""
    bucket = r"([a-z0-9][a-z0-9.\-]*)"
    return (re.compile(rf"https?://{host}/{bucket}/{key}", re.IGNORECASE),
            re.compile(rf"https?://{bucket}\.{host}/{key}", re.IGNORECASE))


def extract_refs(text: str, patterns: tuple[re.Pattern, ...]) -> list[tuple[str, str]]:
    """(бакет, ключ) каждой ссылки на наш endpoint в тексте/JSON."""
    out = []
    for pattern in patterns:
        for bucket, key in pattern.findall(text):
            # Хвостовая пунктуация — из прозы статьи («…/x.jpg.»): с ней ключ не
            # совпал бы с объектом, и живой файл ушёл бы в сироты.
            key = unquote(key).rstrip(".,;:!")
            if key:
                out.append((bucket.lower(), key))
    return out


@dataclass
class References:
    keys: set[str] = field(default_factory=set)            # ключи нашего бакета
    stems: set[str] = field(default_factory=set)
    per_bucket: Counter = field(default_factory=Counter)   # ссылок на каждый бакет endpoint'а
    per_origin: Counter = field(default_factory=Counter)   # schema.table.column → ссылок на наш

    def add(self, text: str, bucket: str, patterns: tuple[re.Pattern, ...], origin: str) -> None:
        for ref_bucket, key in extract_refs(text, patterns):
            self.per_bucket[ref_bucket] += 1
            if ref_bucket == bucket:
                self.keys.add(key)
                self.stems.add(stem_of(key))
                self.per_origin[origin] += 1


@dataclass(frozen=True)
class S3Object:
    key: str
    size: int
    last_modified: datetime


@dataclass
class Classification:
    alive: list[S3Object] = field(default_factory=list)
    orphans: list[S3Object] = field(default_factory=list)   # старше GRACE — кандидаты
    young: list[S3Object] = field(default_factory=list)     # без ссылки, но моложе GRACE
    staging: list[S3Object] = field(default_factory=list)   # video-posts/{id}/upload/ — дело lifecycle
    unknown: list[S3Object] = field(default_factory=list)   # вне известных папок

    @property
    def known(self) -> list[S3Object]:
        return self.alive + self.orphans + self.young


def is_managed(key: str) -> bool:
    return key.startswith(_KNOWN_PREFIXES) or bool(_VIDEO_KEY_RE.match(key))


def is_referenced(key: str, stems: set[str], alive_videos: set[int]) -> bool:
    m = _VIDEO_KEY_RE.match(key)
    if m and int(m[1]) in alive_videos:
        return True
    return stem_of(key) in stems


def classify(objects: list[S3Object], stems: set[str], alive_videos: set[int],
             now: datetime) -> Classification:
    cls = Classification()
    for o in objects:
        m = _VIDEO_KEY_RE.match(o.key)
        if m and m[2].startswith("upload/"):
            cls.staging.append(o)
        elif not is_managed(o.key):
            cls.unknown.append(o)
        elif is_referenced(o.key, stems, alive_videos):
            cls.alive.append(o)
        elif now - o.last_modified < GRACE:
            cls.young.append(o)
        else:
            cls.orphans.append(o)
    return cls


def content_problems(refs: References, bucket: str, listed_keys: set[str],
                     cls: Classification, max_orphan_ratio: float = MAX_ORPHAN_RATIO) -> list[str]:
    """Признаки того, что база и бакет — не пара. Пустой список — сверка пройдена."""
    ours = refs.per_bucket.get(bucket, 0)
    if not ours:
        return [f"в БД нет ни одной ссылки на бакет {bucket} — скан смотрит не в ту базу "
                "или не на тот бакет"]
    problems = []
    others = [(b, n) for b, n in refs.per_bucket.most_common() if b != bucket]
    if others and others[0][1] > ours:
        problems.append(f"ссылок на бакет {others[0][0]} в БД больше ({others[0][1]}), чем на "
                        f"{bucket} ({ours}) — база от другого окружения")
    dangling = len(refs.keys - listed_keys)
    if dangling / len(refs.keys) > MAX_DANGLING_RATIO:
        problems.append(f"{dangling} из {len(refs.keys)} ссылок БД "
                        f"({dangling / len(refs.keys):.1%}) не находят объекта в бакете "
                        f"(порог {MAX_DANGLING_RATIO:.0%}) — база не от этого бакета")
    if cls.alive:
        lag = (max(o.last_modified for o in cls.known)
               - max(o.last_modified for o in cls.alive))
        if lag > MAX_FRESHNESS_LAG:
            problems.append(f"самый новый файл бакета на {lag.days} дн. новее самого нового, "
                            "на который ссылается БД — похоже на устаревшую копию базы")
    known = len(cls.known)
    if known and len(cls.orphans) / known > max_orphan_ratio:
        problems.append(f"сирот {len(cls.orphans)} из {known} ({len(cls.orphans) / known:.1%}), "
                        f"порог {max_orphan_ratio:.0%} — если это ожидаемо, поднимите его "
                        "явно: --max-orphan-ratio")
    return problems


def fingerprint(identity: dict) -> str:
    """Отпечаток кластера и базы. В маркер идёт он, а не сами значения: бакет
    публичный на чтение."""
    raw = f"{identity['system_identifier']}:{identity['database']}"
    return hashlib.sha256(raw.encode()).hexdigest()


def binding_problems(marker: dict | None, identity: dict, bucket: str) -> list[str]:
    if marker is None:
        return [f"в бакете нет маркера {_BINDING_KEY} — привяжите бакет к базе: --bind "
                "(один раз, на заведомо правильной паре)"]
    problems = []
    if marker.get("bucket") != bucket:
        problems.append(f"маркер написан для бакета {marker.get('bucket')!r}, а не {bucket!r}")
    if marker.get("fingerprint") != fingerprint(identity):
        problems.append(
            f"база не та, к которой привязан бакет (привязан при ENV={marker.get('env')!r} "
            f"{marker.get('bound_at')}) — это другой кластер: копия из дампа, локальная база "
            "или другое окружение")
    return problems


# --------------------------------------------------------------------------
# БД и S3
# --------------------------------------------------------------------------

def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


async def collect_references(conn: asyncpg.Connection, bucket: str, endpoint: str) -> References:
    columns = await conn.fetch(_COLUMNS_SQL)
    unreadable = sorted({f"{r['schema']}.{r['tbl']}" for r in columns
                         if not r["readable"] and r["schema"] not in _EXCLUDED_SCHEMAS})
    if unreadable:
        raise SystemExit(
            "ОТКАЗ: роль не может читать таблицы — ссылки из них не попадут в скан, и файлы, "
            "на которые ссылаются только они, выглядели бы сиротами: " + ", ".join(unreadable))
    patterns = url_patterns(endpoint)
    like = f"%{urlsplit(endpoint).netloc or endpoint}%"
    refs = References()
    for r in columns:
        if not r["readable"]:
            continue
        expr = f"{_ident(r['col'])}::text"
        rows = await conn.fetch(
            f"SELECT {expr} AS v FROM {_ident(r['schema'])}.{_ident(r['tbl'])} "
            f"WHERE {expr} ILIKE $1", like)
        origin = f"{r['schema']}.{r['tbl']}.{r['col']}"
        for row in rows:
            refs.add(row["v"] or "", bucket, patterns, origin)
    return refs


async def alive_video_ids(conn: asyncpg.Connection) -> set[int]:
    return {r["id"] for r in await conn.fetch(_ALIVE_VIDEOS_SQL)}


def _s3_client():
    return aioboto3.Session().client(
        "s3", endpoint_url=settings.S3_ENDPOINT, region_name=settings.S3_REGION,
        aws_access_key_id=settings.S3_ACCESS_KEY, aws_secret_access_key=settings.S3_SECRET_KEY)


async def list_objects(s3c, bucket: str) -> list[S3Object]:
    out = []
    async for page in s3c.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            out.append(S3Object(obj["Key"], obj.get("Size", 0), obj["LastModified"]))
    return out


async def read_marker(s3c, bucket: str) -> dict | None:
    try:
        obj = await s3c.get_object(Bucket=bucket, Key=_BINDING_KEY)
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound"):
            return None
        raise
    return json.loads(await obj["Body"].read())


@dataclass
class Scan:
    identity: dict
    refs: References
    objects: list[S3Object]
    cls: Classification
    marker: dict | None
    versioning: str


async def run_scan(conn: asyncpg.Connection, s3c, bucket: str) -> Scan:
    identity = dict(await conn.fetchrow(_IDENTITY_SQL))
    print("Сканирую ссылки в БД...")
    refs = await collect_references(conn, bucket, settings.S3_ENDPOINT)
    videos = await alive_video_ids(conn)
    print("Листаю бакет...")
    objects = await list_objects(s3c, bucket)
    cls = classify(objects, refs.stems, videos, datetime.now(UTC))
    marker = await read_marker(s3c, bucket)
    versioning = (await s3c.get_bucket_versioning(Bucket=bucket)).get("Status", "Disabled")
    return Scan(identity, refs, objects, cls, marker, versioning)


# --------------------------------------------------------------------------
# Вывод
# --------------------------------------------------------------------------

def env_label() -> str:
    if settings.is_prod:
        return "PROD"
    if settings.is_dev:
        return "DEV"
    return "НЕ-ПРОД"


def print_banner(mode: str) -> None:
    line = "=" * 68
    print(line)
    if settings.is_prod:
        print("  !!!  БОЕВОЕ ОКРУЖЕНИЕ  !!!")
    print(f"  Окружение: {env_label()} (ENV={settings.ENV.strip()!r})")
    print(f"  Бакет:     {settings.S3_BUCKET}")
    print(f"  База:      {settings.DB_HOST}:{settings.DB_PORT}/{settings.DB_NAME} "
          f"(роль {settings.DB_USER})")
    print(f"  Режим:     {mode}")
    print(line)


def human(n: int) -> str:
    x = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if x < 1024:
            return f"{x:.1f} {unit}"
        x /= 1024
    return f"{x:.1f} TB"


def _folder(key: str) -> str:
    return key.split("/", 1)[0]


def print_report(scan: Scan, bucket: str) -> None:
    refs, cls = scan.refs, scan.cls
    print(f"\nКластер БД: {scan.identity['database']} (роль {scan.identity['role']})")
    print(f"Ссылок на {bucket}: {refs.per_bucket.get(bucket, 0)} "
          f"(уникальных ключей {len(refs.keys)})")
    for origin, n in sorted(refs.per_origin.items()):
        print(f"  {origin}: {n}")
    others = {b: n for b, n in refs.per_bucket.items() if b != bucket}
    if others:
        print("Ссылки на другие бакеты того же endpoint'а: "
              + ", ".join(f"{b}={n}" for b, n in sorted(others.items())))

    print(f"\nОбъектов в бакете: {len(scan.objects)}")
    rows: dict[str, Counter] = {}
    for name, items in (("живых", cls.alive), ("моложе суток", cls.young), ("сирот", cls.orphans)):
        for o in items:
            rows.setdefault(_folder(o.key), Counter())[name] += 1
    print(f"  {'папка':<20} {'живых':>8} {'моложе суток':>13} {'сирот':>8}")
    for folder in sorted(rows):
        c = rows[folder]
        print(f"  {folder:<20} {c['живых']:>8} {c['моложе суток']:>13} {c['сирот']:>8}")
    print(f"Сирот: {len(cls.orphans)} ({human(sum(o.size for o in cls.orphans))})")
    if cls.staging:
        print(f"Staging видео (чистит lifecycle-правило, не скрипт): {len(cls.staging)}")
    if cls.unknown:
        unknown = Counter(_folder(o.key) for o in cls.unknown)
        print("Вне известных папок (не трогаются никогда): "
              + ", ".join(f"{f}={n}" for f, n in sorted(unknown.items())))
    print(f"Версионирование бакета: {scan.versioning}")


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def write_report(out_dir: Path, bucket: str, cls: Classification) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"orphans-{bucket}-{_stamp()}.tsv"
    # Полный URL первой колонкой — чтобы любую строку можно было открыть в браузере.
    lines = [f"{settings.S3_ENDPOINT.rstrip('/')}/{bucket}/{o.key}\t{o.size}\t"
             f"{o.last_modified.isoformat()}" for o in cls.orphans]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return path


def confirm(bucket: str, action: str) -> None:
    if not sys.stdin.isatty():
        raise SystemExit(f"ОТКАЗ: «{action}» подтверждается в терминале, а TTY нет "
                         "(docker compose exec даёт его по умолчанию).")
    answer = input(f"\n{action} — бакет {bucket}, окружение {env_label()}.\n"
                   "Введите имя бакета для подтверждения: ")
    if answer.strip() != bucket:
        raise SystemExit("Имя не совпало — отменено.")


# --------------------------------------------------------------------------
# Режимы
# --------------------------------------------------------------------------

async def bind(s3c, scan: Scan, bucket: str, max_orphan_ratio: float) -> None:
    problems = content_problems(scan.refs, bucket, {o.key for o in scan.objects},
                                scan.cls, max_orphan_ratio)
    if problems:
        raise SystemExit("ОТКАЗ: привязывать нельзя, сверка по содержимому не пройдена:\n  - "
                         + "\n  - ".join(problems))
    if scan.marker is not None:
        if not binding_problems(scan.marker, scan.identity, bucket):
            print("\nБакет уже привязан к этой базе — ничего не делаю.")
            return
        raise SystemExit(f"ОТКАЗ: в бакете уже есть маркер привязки к другой базе. Если это "
                         f"осознанный переезд — удалите {_BINDING_KEY} вручную в консоли "
                         "хранилища и повторите --bind.")
    confirm(bucket, "Привязать бакет к этой базе")
    body = {"bucket": bucket, "fingerprint": fingerprint(scan.identity),
            "env": settings.ENV.strip(), "bound_at": datetime.now(UTC).isoformat()}
    await s3c.put_object(Bucket=bucket, Key=_BINDING_KEY,
                         Body=json.dumps(body, ensure_ascii=False, indent=2).encode(),
                         ContentType="application/json")
    print(f"\nМаркер записан: {_BINDING_KEY}")


async def apply(conn: asyncpg.Connection, s3c, scan: Scan, bucket: str, expect: int,
                out_dir: Path) -> None:
    orphans = scan.cls.orphans
    if len(orphans) > expect:
        raise SystemExit(f"ОТКАЗ: найдено сирот {len(orphans)}, а --expect {expect}. Картина "
                         "изменилась с dry-run — перезапустите его и разберитесь, откуда рост.")
    if not orphans:
        print("\nСирот нет — удалять нечего.")
        return
    confirm(bucket, f"УДАЛИТЬ {len(orphans)} файлов ({human(sum(o.size for o in orphans))})")

    print("Перечитываю ссылки перед удалением...")
    refs = await collect_references(conn, bucket, settings.S3_ENDPOINT)
    videos = await alive_video_ids(conn)
    final = [o for o in orphans if not is_referenced(o.key, refs.stems, videos)]
    if len(final) < len(orphans):
        print(f"  ожили за время скана: {len(orphans) - len(final)} — не удаляются")

    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = out_dir / f"deleted-{bucket}-{_stamp()}.jsonl"
    header = {"bucket": bucket, "env": settings.ENV.strip(),
              "created_at": datetime.now(UTC).isoformat()}
    manifest.write_text(json.dumps(header) + "\n", encoding="utf-8")
    deleted = failed = 0
    for i in range(0, len(final), _DELETE_BATCH):
        batch = {o.key: o for o in final[i:i + _DELETE_BATCH]}
        resp = await s3c.delete_objects(
            Bucket=bucket, Delete={"Objects": [{"Key": k} for k in batch], "Quiet": False})
        # Пишем после каждой пачки: прерванный прогон всё равно оставит, что снимать.
        with manifest.open("a", encoding="utf-8") as f:
            for d in resp.get("Deleted", []):
                o = batch.get(d["Key"])
                f.write(json.dumps({
                    "key": d["Key"], "delete_marker_version_id": d.get("DeleteMarkerVersionId"),
                    "size": o.size if o else None,
                    "last_modified": o.last_modified.isoformat() if o else None,
                }) + "\n")
        deleted += len(resp.get("Deleted", []))
        errors = resp.get("Errors", [])
        failed += len(errors)
        for err in errors[:5]:
            print(f"  ошибка: {err.get('Key')}: {err.get('Code')} {err.get('Message')}")
    print(f"\nУдалено: {deleted}, ошибок: {failed}")
    print(f"Манифест для восстановления: {manifest}")


async def restore(s3c, bucket: str, manifest: Path) -> None:
    lines = [x for x in manifest.read_text(encoding="utf-8").splitlines() if x.strip()]
    header = json.loads(lines[0])
    if header.get("bucket") != bucket:
        raise SystemExit(f"ОТКАЗ: манифест от бакета {header.get('bucket')!r}, "
                         f"а текущий — {bucket!r}")
    entries = [e for e in map(json.loads, lines[1:]) if e.get("delete_marker_version_id")]
    confirm(bucket, f"Восстановить {len(entries)} файлов (снять delete-marker'ы)")
    restored = failed = 0
    for e in entries:
        try:
            await s3c.delete_object(Bucket=bucket, Key=e["key"],
                                    VersionId=e["delete_marker_version_id"])
            restored += 1
        except ClientError as err:
            failed += 1
            print(f"  ошибка: {e['key']}: {err}")
    print(f"\nВосстановлено: {restored}, ошибок: {failed}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Файлы-сироты в S3. База и бакет — только из конфига приложения.")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="удалить сирот (нужен --expect)")
    mode.add_argument("--bind", action="store_true", help="привязать бакет к этой базе (один раз)")
    mode.add_argument("--restore", type=Path, metavar="MANIFEST",
                      help="снять delete-marker'ы по манифесту прошлого --apply")
    ap.add_argument("--expect", type=int, metavar="N",
                    help="сирот не больше N — число из просмотренного dry-run")
    ap.add_argument("--max-orphan-ratio", type=float, default=MAX_ORPHAN_RATIO,
                    help=f"допустимая доля сирот (по умолчанию {MAX_ORPHAN_RATIO:.0%}%)")
    ap.add_argument("--out", type=Path, default=Path("orphan-reports"),
                    help="куда писать отчёт и манифест")
    return ap


async def main_async(args: argparse.Namespace) -> None:
    bucket = settings.S3_BUCKET
    if args.restore:
        print_banner("RESTORE — снятие delete-marker'ов")
    elif args.bind:
        print_banner("BIND — запись маркера привязки")
    elif args.apply:
        print_banner("APPLY — УДАЛЕНИЕ сирот")
    else:
        print_banner("DRY-RUN — только отчёт, ничего не удаляется")

    async with _s3_client() as s3c:
        if args.restore:
            await restore(s3c, bucket, args.restore)
            return
        conn = await asyncpg.connect(settings.database_dsn)
        try:
            await conn.execute("SET default_transaction_read_only = on")
            scan = await run_scan(conn, s3c, bucket)
            print_report(scan, bucket)
            report = write_report(args.out, bucket, scan.cls)
            print(f"Список сирот: {report}")
            if args.bind:
                await bind(s3c, scan, bucket, args.max_orphan_ratio)
                return

            problems = content_problems(scan.refs, bucket, {o.key for o in scan.objects},
                                        scan.cls, args.max_orphan_ratio)
            problems += binding_problems(scan.marker, scan.identity, bucket)
            if scan.versioning != "Enabled":
                problems.append(f"версионирование бакета {scan.versioning} — удаление было бы "
                                "необратимым (scripts/setup_s3_lifecycle.py --versioning)")
            if problems:
                print("\nУДАЛЕНИЕ ЗАПРЕЩЕНО:\n  - " + "\n  - ".join(problems))
            if not args.apply:
                if not problems and scan.cls.orphans:
                    print(f"\nПроверки пройдены. Для удаления: --apply --expect {len(scan.cls.orphans)}")
                print("\nDRY-RUN — ничего не удалено.")
                return
            if problems:
                raise SystemExit("\nОТКАЗ: удаление запрещено (см. выше).")
            await apply(conn, s3c, scan, bucket, args.expect, args.out)
        finally:
            await conn.close()


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.apply and args.expect is None:
        parser.error("--apply требует --expect N — числа сирот из просмотренного dry-run")
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
