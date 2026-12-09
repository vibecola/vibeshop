# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

**Note:** In Docker containers there is no `uv` — use `python` directly. Locally, use `uv run`.

```bash
# Install dependencies
uv sync

# Run tests (all)
uv run pytest

# Run a single test file
uv run pytest tests/test_advisory_lock.py

# Run a single test by name
uv run pytest tests/test_pipeline_apply.py::test_apply_success -v

# Run async tests (pytest-asyncio is configured automatically)
uv run pytest tests/test_e2e_validate_apply.py

# Lint and format
uv run ruff check .
uv run ruff format .

# Run API server (dev)
uvicorn main:app --host 0.0.0.0 --port 8005

# Run worker
python -m catalog_importer.workers.import_worker

# Run DB migrations
python -m catalog_importer.migrations
```

Tests skip gracefully if PostgreSQL or Redis are unavailable. Fixtures in `tests/conftest.py` provide `pg_pool`, `redis_client`, `fresh_company_id`, `fresh_stream`, and `insert_job`.

## Architecture

**catalog-importer** is a microservice for importing product catalogs into BuildShop — Excel (.xlsx) uploads and **YML feeds by URL** (Yandex Market Language, with periodic auto-sync). It owns: import file storage, job state in PostgreSQL (`catalog_import` schema), the feed-source registry, and Redis Stream commands. It does **not** directly modify product/category/attribute/image tables — those are owned by `api-server`.

The service has two runtime personas:

1. **API** (`catalog_importer/api/`) — FastAPI app on port 8005. Handles file uploads, feed-source CRUD, returns job status, triggers validate/apply lifecycle.
2. **Worker** (`catalog_importer/workers/`) — Processes jobs from a Redis Stream (XREADGROUP + XAUTOCLAIM), executing a two-phase validate→apply pipeline. Also runs the **feed scheduler** coroutine (see below).

### Two-Phase Job Lifecycle

- **Validate phase** (`pipeline/validate.py`): parses XLSX, sends to api-server in dry-run mode — no DB writes.
- **Apply phase** (`pipeline/apply.py`): re-parses the same file, sends to api-server in commit mode, finalizes products, queues image download tasks.
- Jobs transition: `queued` → `running` → `awaiting_apply` (after validate) or `done`/`done_with_warnings`/`downloading_images`/`failed` (after apply).
- **Search is updated once per job, when the job is over, and only for what changed** (`services/job_reindex.py`). api-server knows what changed — it skips unchanged products but answers `updated` for all of them — so every write reports it: `changed` per SKU in upsert-batch (a product whose group got a new category or folder counts too), `changed_product_ids` from images-batch (image set replaced or publication flipped), `changed` from publish-if-ready, the `deleted` list from finalize. The importer stores those ids in `job_changed_products` (migration 030) — after every batch, so a cancel or crash mid-apply doesn't lose what was written — and at the end of the job sends them in one `POST /internal/import/products/reindex`; api-server picks targeted vs full company resync by catalog size and answers the mode, which lands in `stats.reindex` (`no_changes` when nothing changed — a re-uploaded file costs nothing). "The end of the job" is: `run_apply` when no photos are queued (any terminal status, cancelled and failed included); the last photo done or failed (`image_runner`) or the cabinet's image cancel (`intake.cancel_job_images`) otherwise — photos never decide whether to reindex, only when; and the runner when an apply crashes or runs out of attempts (`_reindex_after_failure`). The photo paths go through `jobs.finish_job_from(expected_status="downloading_images")`, a conditional UPDATE, so workers finishing the last photos together, a redelivered message and a cancel produce one request; photo retries produce none. A worker that finds the job already closed sends whatever is still in the set (`_reindex_leftovers`): it may have marked its photo done and still been attaching it when a neighbour saw nothing unfinished and sent the set without that product. The photo worker writes to the set through `deps.pool`, not the lock's connection — the lock holds a transaction, and a rollback after api-server already committed the new photos would erase the entry while the retry gets «same set» back. Ids are taken from api-server's answer, not before the call: image tasks are created for every product with photos on every import, and remembering them up front would reindex the whole photo catalog each time. `run_apply` also calls `finish_job_if_images_complete` right after writing `downloading_images` — photos that finished between the pending count and that write never saw the status, and the job would stay «downloading» with no reindex. `rerank` (in the request and in `stats.reindex`) asks api-server to recompute `feed_rank` for the whole company after a targeted pass; it is true when the apply summary shows created or deleted products, or when there is no summary at all (cancel, crash). `finalize` is sent with `reindex: false` and no longer resyncs on its own. The set is deleted only after api-server accepted it (only the ids sent), so a failed request is retried by the next delivery of the same job; a redelivery with an empty set never overwrites an existing `stats.reindex`. Deploy order: api-server first — an old api-server ignores `reindex: false` (one extra full resync) but has no reindex endpoint (404, logged, set kept). Before this, indexing hung on finalize alone, and a first import whose folders all waited for mapping (`written_with_category == 0` by construction) left products in the DB and out of the cabinet — «Ждут категории» is a Typesense query `category_id:=0`.
- **`stats.changed` and `stats.drafts`** answer what the result screen says. `updated` counts every product that already existed, so `changed` (from api-server's per-SKU `changed`) is what «Изменено» shows and what «Изменений нет» is decided by. `drafts` = `{no_photos, publish_off, categorized}` from `summary.count_drafts`: a new product is written unpublished and only the photo step publishes it, so a written product that is unpublished (api-server's per-SKU `published`) and has no photo URLs in the file stays a draft forever — the screen used to say «Всё прошло гладко» over it. `categorized` is how many of those have a category, because the cabinet's «Черновики» tab shows only those; the rest sit in «Ждут категории». Validate counts new products only — before the write nobody knows whether an existing one is published.
- Validate and apply are **separate jobs** linked via `parent_job_id`. The client must call validate first; apply references the parent job's file.
- **Per-company parsers are a list.** `company_importer_access` (migration 019) is that list, many-to-many, and everything new is written there. `company_settings.custom_importer_slug` is a single column left from when a company could have only one parser; the only reader is `resolve_importer_slug`, for imports started with no slug at all (the wizard always sends one, a feed carries its own). `GET /import/companies/{id}/importers` flattens both for the wizard — the official template first, then whatever the company was given. The admin screen `/admin/importers` in frontend-next reads `GET /import/admin/importers/companies` (union of the two tables, one row per company) and writes only to `access`; it clears `custom_importer_slug` but never sets it, since that column overwrites its previous value silently. `GET /import/importers` exposes the registry itself — without it nothing outside the process can enumerate the slugs, and a copy of that list anywhere else would offer formats `get_import_parser` then rejects. Company names are not in either answer: this service's DB user cannot see `mydb`, api-server joins them in.

### Feed Auto-Sync (YML / Tilda)

- **Parsers** (`importers/registry.py`): `xlsx`, `legacy`, `lighttech`, `mtmltd`, `yml`, `tilda` and `transistor`. The `yml` parser (`importers/yml/parser.py`) reads Yandex Market Language feeds (`.yml`/`.xml`): resolves `categoryId` to the leaf category name via the `<categories>` tree, maps `<offer>` → `ProductRow` (vendorCode→sku with id fallback, vendor→brand, all `<picture>` → image_urls, `<param>`/`country_of_origin`/`dimensions` → characteristics, HTML `description` cleaned via `importers/common/html.py`).
- **Tilda parser** (`importers/tilda/parser.py`, `.json`): reads the merged `getproductslist` response. `parts[]` → category path (`path` as given, else walk `parentuid`), `partuids[0]` picks the product's section; `gallery`/`partuids` are JSON-inside-a-string. sku falls back `edition.sku → sku → externalid → uid` (Tilda's `sku` is empty in practice). `editions` with >1 entry become grouped rows (`group_key = uid`, edition `options` → `is_axis` characteristics); a single edition stays one plain row. `pack_x/y/z`/`pack_m`/`mark` become characteristics. `brand` is a card field shared by all its editions and goes to `ProductRow.brand`; it is absent from some responses (the first page of a section didn't carry it, the second did), so a missing or blank value is simply no brand.
- **Tilda download quirk** (`services/tilda_fetcher.py`): the fetcher **forces `getcurrentpart=<storepartuid>`** on every slice request. Verified against the live API: without it Tilda returns `parts: null`, the parser then resolves no category for any product, every row lands in `no_category`, nothing is upserted and apply dies with «Ни один товар не записан». `getparts=true` — which is what devtools-copied URLs usually carry — does **not** produce `parts` on its own. Never assume the pasted URL is enough; normalize it.
- **Slug detection** (`services/feed_url.py`): the company enters only a URL — `store.tildaapi.com` (or a `/api/getproductslist` path) → `tilda`, everything else → `yml`. `importer_slug` in the API stays as a manual override; a Tilda URL without `storepartuid`/`recid` is rejected at creation (400), not an hour later as a failed sync.
- **URL normalization / duplicates** (`feed_url.normalize_feed_url`): the URL is canonicalized before it is stored, because `UNIQUE (company_id, url)` only catches byte-identical duplicates. A Tilda link copied from devtools carries `c=<timestamp>`, so copying it twice produced two rows pointing at the same store section. Normalization lowercases scheme/host, drops the fragment, sorts the query, and for Tilda strips `c`, `slice`, `size`, `getcurrentpart`, `getparts`, `getoptions` (blacklist, not whitelist — unknown params of other stores are kept). The **path is never touched**: verified on the live API, `/api/getproductslist` without the trailing slash answers 301. `UniqueViolationError` is caught in `intake.create_feed_source`/`update_feed_source` and surfaced as `FeedAlreadyExists` → 409; previously it escaped as a 500 with raw SQL in the body. Normalizing on write is **not enough on its own**: a row stored raw before the change never collides with the canonical URL of a re-add, so `backfills.normalize_feed_source_urls` (run from `catalog_importer.migrations` after the SQL files, on every deploy, idempotent) rewrites existing rows and merges the duplicates it uncovers — survivor is the most recently synced row, and the losers' `feed_source_skus` are copied over **before** deletion so the `delete_missing` union never briefly loses those SKUs.
- **`title` / `raw_url`** (migration 018): a Tilda link shows only `storepartuid`, and the company cannot click it to find out what it is — Tilda gates the API by `Referer` and answers `ERROR:The Catalog is configured for another domain` for any request coming from our pages (verified: no Referer or the shop's own domain → 200 JSON). So a feed carries an optional `title`, shown in the card instead of the link, and `raw_url` keeps the link exactly as pasted. `url` stays canonical — it is what `UNIQUE` compares and what the fetcher requests — but it is never what the company is shown.
- **Feed sources** (`services/feed_sources.py`, table `catalog_import.feed_sources`): a company registers a feed `{url, interval_hours ≥ 1, importer_slug, delete_missing}`. Managed via API routes `GET/POST /import/companies/{id}/feeds`, `PATCH/DELETE /import/feeds/{id}`, `POST /import/feeds/{id}/sync` (manual sync, ≤ 1/hour), `POST /import/companies/{id}/feeds/probe` (see «Проба ссылки» below — the only route in the section that writes nothing).
- **Scheduler** (`workers/scheduler.py`): a coroutine started inside the worker process (when `SCHEDULER_ENABLED`). Every `SCHEDULER_TICK_S` a single leader (session-level `pg_try_advisory_lock(hashtext('yml_scheduler'))`) processes due feeds. `tick_feed_source` advances `next_sync_at` first, downloads the feed (`services/feed_fetcher.py`: streaming + sha256 + SSRF guard + size limit), skips unchanged feeds by hash (`skipped_unchanged`), else creates a validate job with `auto_apply=true`. The downloaded file's extension comes from the parser (`ImportParser.download_suffix`), because `parse_file` validates the suffix — a hardcoded `.yml` would reject Tilda's `.json`. Временная ошибка скачивания (DNS, таймаут, 5xx) идёт через `feed_sources.mark_retry` — см. «Повтор временной ошибки» ниже.
- **`delete_missing` across several feeds** (`services/feed_source_skus.py`, table `feed_source_skus`): `finalize_products` deletes everything of the company that is absent from the SKU list it receives, so a single feed's rows are not a safe list — a company may have several feeds (one Tilda URL = one `storepartuid`, i.e. one section). Every successful feed apply rewrites its own SKU set (**regardless of `delete_missing`** — a feed that never deletes still has to protect its products from a neighbour's sync), and finalize is called with the union of all the company's sets. Feeds therefore stay on independent schedules and no one waits for a "run" to finish: a feed skipped by hash or failing to download keeps its last successful set, and deleting the source (ON DELETE CASCADE) is what lets its products be removed. Manual uploads (no `feed_source_id`) keep the old "the file is the whole catalog" semantics.
- **A new source syncs at once, and every step of a sync is visible.** `create_feed_source` ends with `request_sync_now` — the same request the «Синхронизировать сейчас» button makes — so «Добавить» starts the import (a button-only source used to never download at all, the others waited for a scheduler tick with no status) and returns the row already `queued`. The scheduler writes `last_sync_status='downloading'` right after advancing `next_sync_at` and before fetching: `running` is only set once the file is down and the job exists, and a many-slice Tilda or the 112 MB Transistor feed takes minutes, during which the card used to show nothing. So a source goes `queued` → `downloading` → `running` → `ok`/`failed`/`skipped_unchanged`, and the frontend (`feedStage` in `ImportDashboard.tsx`) names each step, switching to the job's own step (checking, writing N%, photos) once the job exists. Two exits could otherwise leave `downloading` forever: an exception no branch of `tick_feed_source` knows (`_process_due_sources` → `_fail_after_crash`: `failed` and the manual request cleared) and a worker restart mid-download (`requeue_interrupted_downloads`, called by the leader when it takes the lock — the lock is single, so whatever is `downloading` at that moment belonged to the previous leader — puts it back as a manual request instead of waiting out the interval `next_sync_at` was already pushed to). The column is plain `TEXT` with no CHECK; migration 013's comment listing four values is outdated.
- **Auto-apply** (`workers/pipeline/auto_apply.py`): a validate job with `auto_apply=true` enqueues its own apply job on success (inherits `feed_source_id`/`delete_missing`). On apply completion, `feed_sources.mark_synced` records status and advances `next_sync_at`.

### Worker Concurrency Model

- **Company-level advisory lock** (`workers/advisory_lock.py`): `pg_advisory_xact_lock(hashtext("catalog_import:company:{company_id}"))` — one job per company at a time, parallel across companies.
- **Lease-based heartbeat** (`workers/lease.py`): worker refreshes `lease_expires_at` every `WORKER_HEARTBEAT_S` (default 40s). If a worker crashes, the lease expires and another worker reclaims the job via XAUTOCLAIM after `WORKER_RECLAIM_IDLE_MS` (default 5min).
- **Error types** (`workers/errors.py`): `RetriableError` (5xx, network — lease reset so another worker reclaims immediately) vs `BusinessError` (4xx — job fails permanently, no retry).

### Image storage — S3

Product images downloaded during import go **directly to S3** (`clients/s3.py`, aioboto3) — the former MediaBucket gRPC service is gone. Image processing (EXIF auto-orient, resize ≤2000px, WebP thumbnail ≤`_THUMB_SIZE` px) runs in a thread pool via `utils/image_processing.py`, a byte-identical copy of api-server's module, so results match. Storage failures are raised as `RetriableError` so the image worker retries.

Обработка ограничена двумя лимитами (NEC-471, зеркало api-server): `MAX_IMAGE_PIXELS = 50_000_000` в `utils/image_processing.py` (decompression bomb, проверка по заголовку до декодирования) и `_IMAGE_SEM = asyncio.Semaphore(4)` в `clients/s3.py` — потолок одновременных обработок PIL, иначе дефолтный пул `asyncio.to_thread` держит до 32 битмапов разом. `Image.DecompressionBombError` поднимается как `BusinessError`, а не `RetriableError`: картинка поставщика от повтора меньше не станет, ретраить её вечно бессмысленно.

Object key = `{image_upload_bucket}/{sha256}.{ext}` (default folder `products/imports`), thumbnail `..._thumb{_THUMB_SIZE}.webp` (сейчас `_thumb512.webp`) sharing the same hash — размер входит в ключ, см. тот же раздел в api-server/CLAUDE.md. The key is the **sha256 исходных байт**, computed inside the client — одинаковый файл всегда попадает в один ключ (дублей в S3 нет, повторная заливка идемпотентна; перед `put` делается `head_object` и заливка пропускается, если объект уже есть).

URLs are stored **absolute** (`{S3_ENDPOINT}/{S3_BUCKET}/...`) — never strip the host when writing, api-server's DB holds absolute URLs. Config: `S3_ENDPOINT`, `S3_REGION`, `S3_BUCKET` (dev default `blagoustroymediadev`; prod sets `blagoustroymedia`), `S3_ACCESS_KEY`/`S3_SECRET_KEY` via `*_FILE` secrets (`secrets/s3_access_key.txt`, `secrets/s3_secret_key.txt`).

The bucket is pinned to the environment and validated at startup (`validate_s3_bucket_matches_env`, mirrors api-server): `ENV=prod|production` accepts only `blagoustroymedia`, and **every other** `ENV` rejects it. The non-prod side is deliberately `not is_prod`, not `is_dev`: `ENV=staging`/`local`/empty/`dev ` (trailing space or a CR from a CRLF `.env`) are not the dev branch either, and under an `is_dev` check they fell through both branches and silently got the production bucket. `is_prod`/`is_dev` strip the value for the same reason. A mismatch is a hard crash, not a warning — the image worker uploads on its own, so a wrong bucket means prod images land in dev storage (with prod-DB URLs pointing at a bucket that gets wiped) or dev test images land in the public-read prod bucket, and content-addressed keys make them indistinguishable afterwards. Because the check runs on every `Settings()`, all prod importer containers set `S3_BUCKET=blagoustroymedia` in `docker-compose.yml` — including api/worker/migrate, which never touch S3.

### Key Modules

| Path | Responsibility |
|------|----------------|
| `catalog_importer/config.py` | Pydantic-settings config; supports `*_FILE` Docker secrets |
| `catalog_importer/services/jobs.py` | All DB queries: insert, fetch, update job status/lease/stats |
| `catalog_importer/services/intake.py` | Request handlers wiring API routes to jobs + stream |
| `catalog_importer/clients/api_server.py` | HTTP client to api-server; batching, exponential backoff retry |
| `catalog_importer/clients/s3.py` | S3 upload for product images (was MediaBucket gRPC) |
| `catalog_importer/utils/image_processing.py` | EXIF auto-orient, resize, WebP thumbnail (byte-identical copy of api-server's) |
| `catalog_importer/workers/runner.py` | `process_message` — orchestrates the validate/apply dispatch |
| `catalog_importer/workers/pipeline/` | validate, apply, batches, mapping, image_tasks, summary, auto_apply |
| `catalog_importer/workers/scheduler.py` | Feed scheduler: leader lock, due-feed tick, validate-job enqueue |
| `catalog_importer/services/feed_sources.py` | Feed-source CRUD + due/mark_synced queries |
| `catalog_importer/services/feed_fetcher.py` | Feed download: streaming, sha256, SSRF guard, size limit |
| `catalog_importer/services/tilda_fetcher.py` | Tilda download: forces `getcurrentpart`, walks `slice`/`size` to `total`, merges into one JSON |
| `catalog_importer/services/feed_url.py` | Parser detection by feed URL (yml / tilda) + URL validation |
| `catalog_importer/importers/source_rules.py` | Правила источника → параметры парсера (NEC-547) |
| `catalog_importer/services/rule_preview.py` | Подсказка и предпросмотр правила в числах, без записи |
| `catalog_importer/services/feed_source_skus.py` | Per-feed SKU sets — the union backing `delete_missing` |
| `catalog_importer/importers/registry.py` | Parser registry: xlsx, legacy, lighttech, mtmltd, yml, tilda, transistor; extensible by slug |
| `catalog_importer/importers/yml/` | YML (Yandex Market Language) feed parser |
| `catalog_importer/importers/tilda/` | Tilda `getproductslist` JSON parser |
| `catalog_importer/importers/transistor/` | Выгрузка Transistor/Arlight (`products.xml` + четыре справочника рядом) |
| `catalog_importer/importers/common/html.py` | Shared HTML→text helper (`html_to_text`) |
| `catalog_importer/services/postgres.py` | asyncpg pool creation |

### Configuration

Environment variables (or `*_FILE` variants pointing to Docker secrets):

| Variable | Default | Notes |
|----------|---------|-------|
| `DB_HOST/PORT/USER/PASSWORD/NAME` | — | PostgreSQL connection |
| `REDIS_URL` | — | Redis connection |
| `API_SERVER_URL` | — | api-server base URL |
| `API_SERVER_ADMIN_TOKEN` | — | Auth token for api-server |
| `IMPORT_STREAM_NAME` | `catalog_import:imports` | Redis Stream name |
| `WORKER_CONSUMER_GROUP` | — | Redis consumer group |
| `WORKER_LEASE_TTL_S` | 120 | Job lease duration |
| `WORKER_HEARTBEAT_S` | 40 | Heartbeat interval |
| `WORKER_RECLAIM_IDLE_MS` | 300000 | XAUTOCLAIM idle threshold |
| `WORKER_MAX_ATTEMPTS` | 3 | Max job retry attempts |
| `IMAGE_WORKER_CLAIM_EVERY` | 20 | Каждый N-й круг начинать с pending, а не с новых |
| `API_GATE_POLL_S` | 3 | Первая пауза между пробами `/health` api-server |
| `API_GATE_MAX_POLL_S` | 30 | Потолок этой паузы |
| `IMAGE_RECONCILE_EVERY_S` | 60 | Как часто сверять очередь с базой (только на простое) |
| `IMAGE_RECONCILE_STALE_S` | 120 | Возраст, с которого `pending` считается выпавшим |
| `IMAGE_RECONCILE_BATCH` | 2000 | Сколько задач возвращать в очередь за круг |
| `API_BATCH_SIZE` | 200 | Rows per api-server batch |
| `API_BATCH_TIMEOUT_S` | 60 | Per-batch HTTP timeout |
| `UPLOAD_DIR` | — | File storage path |
| `MAX_UPLOAD_MB` | — | Upload size limit (also caps feed body) |
| `FEED_FETCH_TIMEOUT_S` | 120 | Feed download timeout |
| `SCHEDULER_TICK_S` | 60 | Feed scheduler tick interval |
| `SCHEDULER_ENABLED` | true | Run the feed scheduler in the worker |
| `GOOGLE_DRIVE_SA_FILE` | `secrets/google_drive_sa.json` | Ключ service account; приоритетнее API key |
| `GOOGLE_DRIVE_API_KEY` | — | Fallback, если ключа SA нет (`*_FILE` вариант тоже) |

### Database Schema

All tables live in the `catalog_import` PostgreSQL schema. Migrations run in order from `migrations/` via `catalog_importer/migrations.py`. Current migrations: 001 (schema + tables), 002 (phase/status columns), 003 (archived_at), 004 (status/step/image uniqueness), 005 (rename no_delete → delete_missing), 006 (image_tasks lease), 007 (image_tasks uploaded/attach state), 008 (image_tasks publish_requested), 009 (image cancel status), 010 (cancelled status), 011 (request_ip + import_deletions audit), 012 (strip finalize deleted list), 013 (feed_sources + jobs.feed_source_id/auto_apply), 014 (category_mappings), 015 (category_mappings product_count), 016 (image_tasks thumbnail_url), 017 (feed_source_skus), 018 (feed_sources title + raw_url), 019 (company_importer_access), 020 (feed manual sync requests), 021 (category_mappings sample_names), 022 (parse_requests + feed_sources.state), 023 (feed_sources.rules), 024 (feed_sources.consecutive_failures), 025 (feed_sources.failing_since), 026 (снятие 'pending_parser' — заявки на разбор убраны), 027 (category_path_sources — какой источник приносил какую папку), 028 (сброс хешей фидов), 029 (image_tasks.product_created — товар создан этим прогоном), 030 (job_changed_products — товары, которые поменял прогон, для переиндексации в конце задачи), 031 (сброс хешей упавших фидов), 032 (image_tasks.completion_attempt), 033 (частичный индекс незаконченных фото — дешёвая проверка «не последнее ли фото»), 034 (feed_sources.account_deleted_at — фиды удалённого аккаунта стоят, но не удаляются: отметку ставит и снимает api-server через `POST /import/companies/{id}/feeds/suspend|resume`, `due_for_sync` такие фиды пропускает вместе с ручной просьбой о синхронизации, а `enabled` не трогается, поэтому после восстановления аккаунта выключенный компанией фид остаётся выключенным; через месяц, когда восстановления уже не будет, очистка аккаунта зовёт `DELETE /import/companies/{id}/feeds` → `feed_sources.purge_for_company`: фиды, их наборы артикулов, сопоставление папок и связи «источник → папка» удаляются, история задач остаётся).

### Google Drive: service account, а не API key

Картинки AppHome лежат в публичной папке Drive и качаются по `gdrive://`-ссылкам из манифеста. С **API key** это не работает на объёме: Drive считает квоты `alt=media` по IP и после ~170 файлов подряд отвечает 403 с HTML-страницей «We're sorry... automated queries» — метаданные того же файла при этом отдаются с 200, то есть доступ к папке в порядке. Проверено на живой папке (3070 файлов): под баном API key получает 403 на любую картинку, а service account в ту же секунду качает её штатно.

Поэтому основной способ авторизации — **service account** (`secrets/google_drive_sa.json`, `resolved_google_drive_sa_file`); API key остался fallback-ом и подхватывается, только если ключа SA нет на диске. Папку надо расшарить на `client_email` аккаунта — IAM-роли для Drive не нужны, доступ даёт именно шаринг. Refresh токена идёт через `_HttpxAuthRequest`: штатный `google.auth.transport.requests` тянет `requests`, а весь сервис живёт на httpx, и ради одного запроса раз в час вторая http-библиотека в образе не нужна.

Защита от троттлинга осталась и с SA — она дешёвая, а лимиты Google не бесконечны:
- 403 больше не считается фатальным. `_raise_for_status` читает тело и по `error.errors[].reason` (`userRateLimitExceeded`, `rateLimitExceeded`, `dailyLimitExceeded`, `quotaExceeded`, `sharingRateLimitExceeded`, `backendError`) либо по факту не-JSON тела поднимает `GoogleDriveThrottled` → `RetriableError`. Раньше любой 403 шёл в `ValueError` и убивал image-задачу навсегда: одна волна бана сожгла 294 картинки из 464.
- `insufficientFilePermissions`/`forbidden` остаются постоянной ошибкой — ретраить закрытый доступ бессмысленно.
- `_MAX_CONCURRENT_DOWNLOADS = 2` и общий на клиент cooldown (`_THROTTLE_COOLDOWN_S = 600`): после первого троттлинга скачивания **не ходят в сеть вовсе**, пока cooldown не истечёт — каждый новый запрос под баном только продлевает его. Cooldown накрывает только скачивание; `build_manifest` и метаданные продолжают работать, иначе встал бы планировщик.
- `download_google_drive_image` делает 3 повтора с паузами 3/10/30 с прямо в задаче (heartbeat держит лизинг). Без этого `RetriableError` перекладывал задачу в стрим мгновенно, и очередь превращалась в busy-loop по Google — за одну блокировку в стриме накопилось 3595 сообщений.

### Parse issue codes (NEC-548)

Каждый парсер отдаёт `list[ParseIssue]`, а не `list[str]`: `{code, subject, text}`
(`importers/xlsx/product_row.py`). До кодов причина считалась по человеческому
тексту — `summarize_parse_errors` резала «Товар X: цена — цена пуста» по первому
`": "` и группировала хвост. Это ломалось дважды: одна беда с двумя
формулировками («цена — цена пуста» у товара, «вариант 7 без цены» у варианта)
делила счётчик пополам, а экран из текста не мог вывести действие — он не
отличал «нет цены», которую чинит продавец, от «сломан XML», который чиним мы.

`__str__` повторяет прежнюю строку символ в символ, и **`stats.parse_errors`
по-прежнему список строк**: его читают оба фронта (`db-load.js`,
`frontend-next/src/lib/catalog-import.ts`) как `string[]`. Код едет рядом, в
`stats.parse_reasons`, где элемент уже был словарём и новое поле ничего не
ломает. Рендер в строку живёт в трёх местах: `pipeline/summary.py` и ветки «не
разобралось ничего» в `validate.py` и `apply.py` (последние две собирают stats в
обход `build_*_summary`, поэтому их легко забыть — ParseIssue в JSON не
сериализуется, и забытое место роняет воркер).

Код заводится тогда, когда у него **свой набор выходов** на экране. Поэтому
`price_missing` и `price_invalid` разные (пустую цену лечит правило источника
«она у нас в описании», «договорную» в поле цены — только правка выгрузки), а
`priceold` и `quantity` делят один `value_invalid`. Различие «пусто» против
«написано не то» приходит из типа исключения, а не из текста: `parse_decimal`
и `parse_required_str` поднимают `MissingValueError` (подкласс `ValueError`,
все существующие `except ValueError` работают как работали).

Текущий набор: `name_missing`, `price_missing`, `price_invalid`, `sku_missing`,
`sku_duplicate`, `value_invalid`, `category_path_truncated`, `row_invalid`,
`reference_missing`. Шаблонные парсеры (`xlsx`, `legacy`, `lighttech`) склеивают
все беды строки в одну ошибку и потому дают `row_invalid`: виноватое поле там не
одно, а выход общий — правка строки в файле. Строка, приехавшая без кода (задача,
разобранная до NEC-548), получает `unknown` и группируется по тексту, как
раньше: свалить «пустой title» и «цена пуста» в одну кучу было бы хуже, чем не
группировать.

`summarize_parse_errors(..., limit=None)` отдаёт все причины; по умолчанию их
две — это размер плашки в карточке фида, а не свойство отчёта.

### Правила источника: соглашение магазина как данные (NEC-547)

NEC-537 развёл «формат» (что внутри файла) и «транспорт» (как файл попадает к
нам). Третьей оси там не было, а случай компании 41 лежит именно на ней:
**соглашение конкретного магазина**. Формат тот же (Tilda), транспорт тот же
(ссылка), отличается одно — цена написана текстом в `descr`.

`feed_sources.rules jsonb` (миграция 023) и есть это место. **Слаг остаётся про
формат, правила — про соглашение**, и разница практическая: формат заводится
выкладкой, соглашение — галочкой в админке.

**Форк доказуемо выражается правилами.** `importers/sonandsova/parser.py` был
146 строк, из которых собственно форк — два значения; `tilda/parser.py` уже
принимал оба параметрами. Теперь реализация живёт в `importers/source_rules.py`,
а форк усох до 62 строк и держится только тем, что источник компании 41 на него
ссылается. `tests/test_source_rules.py` сравнивает построчно разбор форка и
разбор правилами на живой фикстуре: артикулы, цены, флаги «под заказ», оси.

    {"price_from_descr": {"pattern": "from_amount"},
     "edition_axes":     {"source":  "json_options"}}

**Только именованные шаблоны, регулярка из БД в парсер не попадает.** Соблазн
очевиден: положить готовый regex и закрыть любой магазин без кода. Против три
довода, и каждого хватило бы отдельно. Regex не читает тот, кто настраивает
правило (человек знает «цена у них в описании со словом от», а не
`(?:\d[\d.,\s]*?)`); его не видит ревью, потому что он приезжает из базы; и
одной строкой в базе он вешает воркер катастрофическим бэктрекингом.

Шаблон сегодня один — `from_amount`, и это осторожность, а не бедность.
Безъякорный («первое число с валютой») повторил бы ошибку, из-за которой якорь и
появился: «Доставка 500 руб. Цена от 120.000 ₽» уезжало ценой 500 ₽. Якорь «от»
здесь семантика, а не эвристика — по нему товар помечается `is_custom`, и клиент
рисует префикс «от».

**Незнакомое правило — громкая ошибка** (`SourceRuleError`, код `rule_invalid`),
а не тихо пропущенное. Правила пишет админка, а не поставщик; молча выброшенное
правило означало бы каталог без 123 цен и никакого следа, а компания увидела бы
«нет цены» и пошла чинить то, что у неё в порядке. По той же причине непустые
правила для парсера без адаптера (`ImportParser.rule_adapter is None`) — тоже
ошибка.

**Обе фазы читают правила из одного места** — `workers/pipeline/source_rules.py`.
Разойдись validate и apply, предпросмотр показал бы одно, а в каталог уехало бы
другое, и заметить это можно было бы только сравнив два экрана.

**Система не догадывается, где лежит цена, — она измеряет и предлагает.**
`services/rule_preview.py`: `suggest_price_rules` примеряет известные шаблоны к
последнему скачанному фиду и возвращает те, что реально что-то добавляют;
`preview_rules` даёт обе стороны решения и остаток («сейчас у 79, станет у 202,
без цены останется 21») плюс примеры для сверки с витриной. Ничего не пишется:
предпросмотр с последствиями не нажимают, а угаданное правило, применённое само,
— это тихо испорченный каталог. Файл берётся из последней задачи источника;
исходные файлы импорта не удаляются (`services/cleanup.py`), но существование на
диске всё равно проверяется.

Ручки: `GET /import/feeds/{id}/rule-suggestions` (ничего не меняет),
`PATCH /import/feeds/{id}` с `rules`. Обе админские: в api-server это
`/admin/feeds/{id}/rule-suggestions` и `/admin/feeds/{id}/rules`, а компанейский
`FeedUpdateRequest` поля `rules` не имеет вовсе — выбор поля это часть разговора
о выгрузке магазина, а не настройка вроде интервала синхронизации. Экран —
карточка источника в админке (`/admin/catalog-import`).

## Проба ссылки: что внутри фида, до создания источника (NEC-545)

Узнать, что мы прочитаем по ссылке, можно было единственным способом: завести
источник и дождаться прогона. Цена этого известна поимённо — компания 41, не
поняв, работает ли общий фид, завела **девять** источников по одному на
категорию, каждый с `delete_missing`, и каждая синхронизация удаляла товары
соседей. Плохой ответ на вопрос «а что там внутри» стал причиной потери данных.

`POST /import/companies/{id}/feeds/probe` (`services/feed_probe.py`) скачивает
фид во временный файл, опознаёт формат, считает товары и **ничего не пишет**:
ни источника, ни задачи. Файл удаляется тут же — задачи за ним нет,
и убрать его больше некому. Поэтому пробу можно звать сколько угодно раз.

**Формат определяется по СОДЕРЖИМОМУ** (`services/feed_sniff.py`), а не по
домену. `feed_url.detect_importer_slug` отвечает на другой вопрос — «каким
парсером пробовать» — и объявляет YML всё, что не Tilda и не Google Диск:
иначе ссылку пришлось бы отклонять на создании, не заглянув внутрь. Ошибается
он поэтому регулярно, и узнаётся это через час словами «В YML отсутствует
элемент `<shop>`», которые компания читает как свою вину. Снифер смотрит на
корень: `yml_catalog`/`shop` → YML, `КоммерческаяИнформация` → выгрузка 1С,
JSON с `products` → Tilda, `<html` → страница сайта. Кодировку берёт из
объявления XML: cp1251 в выгрузках 1С жив до сих пор, а в utf-8 её корень не
читается вовсе.

**Слаг из содержимого не затирает покомпанийный форк.** По байтам `sonandsova`
неотличим от `tilda` — это тот же JSON. Взяв слаг снифера буквально, проба
считала бы каталог общими правилами и показала магазину, у которого цена лежит
в описании, ноль цен (`feed_probe._same_family`).

**Ответов девять, и у каждого свой выход**: прочитали / товаров ноль / формат
наш, файл битый / это страница магазина / формат назвали, читать не умеем /
не узнали вовсе / не открылось навсегда / не открылось сейчас / до сети не
дошли. Слив их в «не получилось», экран потерял бы ровно то, ради чего пробу и
заводили. Числа при неудаче — `null`, а не ноль: «товаров ноль» и «мы их не
считали» это разные новости.

Отдельно стоят два. **«Страница сайта»** — самая частая ошибка (вставили адрес
магазина вместо выгрузки), и чинится она другой ссылкой, а не разговором с
поставщиком. **«Формат назвали, читать не умеем»** — выгрузка 1С по ссылке:
единственный парсер CommerceML в реестре берёт снимок папки Google Диска, а не
одиночный XML. Объявить её «незнакомым форматом» значило бы потерять
единственное, что мы про неё знаем.

**Разбор идёт в отдельном потоке** (`asyncio.to_thread`), как и подбор правил:
десятки мегабайт XML в обработчике HTTP кладут весь процесс API. Таймаут у
пробы свой, полминуты вместо двух: за автосинком никто не сидит, а за пробой
сидит человек, нажавший кнопку.

**Ссылка незнакомого формата источником не становится.** Раньше её сохраняли
в состоянии `pending_parser` и заводили заявку на разбор; и то и другое снято
(миграция 026). Сохранённая ссылка без очереди, которая её разбирает, это
молчащий источник, обещающий работу, которой никто не ведёт. Проба отвечает
про формат до создания, и экран на таком ответе кнопку сохранения не
показывает.

**Выгрузка 1С — тот же приём, и там он нужнее.** CommerceML это стандарт самой
1С, а не самописный формат каждой компании: схема одна у всех, кто нажал
«выгрузить в интернет-магазин», поэтому парсер один. Различаются соглашения
внутри, и три из них были **молчаливыми** — давали не отказ, а неверные данные:

- **цена**: `_select_prices`, не найдя «для сайта» и «рознич», брала ПЕРВУЮ
  ПОПАВШУЮСЯ. У магазина с типами «Опт 1» и «Интернет-магазин» это оптовая цена
  в розничном каталоге, и заметить это можно было только сверив витрину с 1С;
- **зачёркнутая цена**: розница навязывалась как «старая»;
- **остаток**: складывались ВСЕ склады, и «Резерв» уезжал на витрину
  количеством, которого там нет.

Четвёртое соглашение, артикул (`Артикул` → реквизит `Код` → `Ид`), молчаливым
не было — товар без всего этого даёт видимый `sku_missing`, — но выбрать его
тоже надо уметь. Все четыре стали правилами (`CommerceMlRules`): `price_type`,
`old_price_type`, `stock.warehouses`, `sku_field`. Пустое значение любого поля
означает «как раньше»: правило добавляет выбор, а не меняет умолчание.

**Ид типа цены — GUID, и угадывать его некому.** Список объявлен в самой
выгрузке (`ТипыЦен`), парсер его и так читает, и `collect_price_types` отдаёт
его наружу. `rule_preview.suggest_price_types` показывает названия, данные
магазином, и рядом `covers` — у скольких товаров цена по этому типу вообще
есть. Тип, объявленный в справочнике и пустой у товаров («Закупочная»),
встречается постоянно, и выбрав его вслепую, админ обнулил бы каталог.

Мера у 1С другая, чем у Tilda: там правило цену **добавляет** («станет у 202
вместо 79»), здесь **меняет** — цена есть у всех, вопрос лишь в том, чья она.
Поэтому предпросмотр считает и `adds`, и `changes`, а примеры несут
`price_before`: «было 500, стало 900» проверяется по витрине, а просто «900» ни
о чём не говорит.

**Склады и поля артикула подбираются так же, а мера у них своя.**
`collect_warehouses` собирает список **из остатков**, а не из справочника
`Склады`: фильтр `stock.warehouses` работает по ид, встреченным в остатках, и
склад, объявленный только в остатках, промолчав, мы вычли бы из суммы, не дав
его выбрать. Названия при этом берутся из справочника, а без него показывается
ид. Рядом с каждым складом стоит, сколько остатка на нём лежит и у скольких
товаров: «Витрина 7» против «Резерва 40» — это и есть весь выбор.
`collect_sku_coverage` отвечает на второй вопрос: у скольких товаров поле
заполнено. `Ид` есть всегда, `Артикул` часто пуст, а товар без артикула не
загружается вовсе.

Оба списка едут в ответе подсказки **отдельно** от `suggestions`, и это не
аккуратность, а честность меры: правило склада цену не меняет, и пройдя через
`preview_rules`, оно показало бы «изменится у 0» — то есть убедило бы админа,
что не работает. И это **варианты, а не готовые правила**: тип цены магазин
выбирает один, а складов держит сколько угодно, поэтому список из галочек
собирает экран.

Из той же логики следует правка жалобы: названное правилом поле артикула
называется и в `sku_missing`. «Отсутствуют Артикул, Код и Ид» после `sku_field`
неправда — два поля из трёх мы и не смотрели, а компания пошла бы проверять в
1С все три.

**Порядок снятия форка `sonandsova`** (ещё не сделан) лежит готовым скриптом:
`scripts/sonandsova_to_rules.sql`. Записать `SONANDSOVA_RULES` в
`feed_sources.rules` источника компании 41, сменить `importer_slug` на `tilda`
и **снять доступ к форку** (`company_importer_access`); убедиться, что
синхронизация прошла; только после этого убирать слаг из реестра и
`PERSONAL_FORKS` в `services/feed_url.py`. Обратный порядок роняет её импорт.

Три места, где этот перевод ломается молча, и все три закрыты в скрипте.
`last_feed_hash` обязан обнулиться: планировщик сравнивает отпечаток фида с
этим полем и пропускает синк при совпадении, а фид не менялся — менялись
правила, и без сброса новый разбор не запустился бы никогда. Доступ к форку
обязан сняться той же транзакцией: `_apply_company_fork` подставляет форк ПО
КОМПАНИИ при каждой правке источника, и оставленный доступ вернул бы слаг сам.
А строка правил в скрипте — копия `SONANDSOVA_RULES`, и её расхождение с
оригиналом ловит `tests/test_sonandsova_runbook.py`, а не человек в момент
выкладки.

### Незнакомый формат и полоса неудач

Заявок на разбор больше нет: очередь `catalog_import.parse_requests`, парковка
источника в `pending_parser` и оба экрана к ней сняты. Таблица и колонка
`feed_sources.state` остались в базе (миграции 022 и 026), кода, который их
наполняет, — нет. Что от той работы уцелело и почему:

**Незнакомый формат называется незнакомым.** `detect_importer_slug` отдаёт
`yml` всему, что не Tilda и не Google Drive, — иначе ссылку пришлось бы
отклонять на создании, не заглянув внутрь. Выгрузка Битрикса доезжала до
YML-парсера и падала с «В YML отсутствует элемент `<shop>`»: формально верно,
читается как «вы прислали сломанный YML». Корень, не входящий в `_YML_ROOTS`,
поднимает `FormatNotRecognized` (`importers/xlsx/product_row.py`, `code =
"format_unknown"`) с текстом про то, что увидели, а не про то, чего не хватило.
Корень `yml_catalog` без `<shop>` остаётся обычной `ImportValidationError`:
формат мы узнали, и виноват файл, а не мы.

**Код падения целиком доезжает до задачи.** `ImportValidationError.code`
(`None` по умолчанию) читается раннером через `getattr` и уходит в
`stats.error_code` через `jobs.merge_stats`. Именно merge, а не
`finish_job(stats=...)`: тот заменяет объект целиком (`COALESCE`, не merge), и
падение поздней фазы стёрло бы всё уже посчитанное.

**Повтор временной ошибки — с отступом и со следом.** DNS, таймаут, 5xx.
Раньше ветка `FeedFetchRetriable` возвращала источник в «созревшие»
(`set_next_sync_at(now())`) и не писала в строку ничего. Опечатка в домене
стучалась каждый тик — 1200 попыток в сутки, — а компания видела «Ещё не
обновлялось»: беда была известна логам и неизвестна тому единственному, кто мог
её починить. Теперь `feed_sources.mark_retry` пишет статус, текст ошибки,
`consecutive_failures + 1` и `failing_since` (начало полосы, миграция 025), а
отступ считает `scheduler._retry_delay`: тик, 5 минут, 15 минут, час, дальше
штатный интервал источника. Первую неудачу прощаем тиком — сеть моргнула.

Отступ и есть весь ответ на затяжную беду: остановить источник теперь некому и
незачем, а раз в интервал он спрашивает ровно так же часто, как имеет смысл
спрашивать вообще. Ошибка при этом видна в карточке источника, и чинит её тот,
у кого выгрузка.

Нажатие «Синхронизировать сейчас» временная ошибка **гасит**
(`clear_sync_request`). `due_for_sync` берёт источник с непогашенной просьбой
мимо `next_sync_at`, и оставленная отметка отменяла бы весь отступ: одно
нажатие означало бы повтор каждый тик навсегда. Ответ компании при этом есть —
он в карточке источника.

### Transistor (Arlight): выгрузка из пяти файлов

`importers/transistor/parser.py`, слаг `transistor`, `.xml`. Дилерская выгрузка
Arlight с `assets.transistor.ru` (API v3): корень `data version="3.00"`, дети —
`product`. Формат опознаётся по корню; `data` без единого `<product>` — это
**сломанный файл, а не чужой формат**: корень `data` носят и справочники, и
ткнуть фидом в `groups.xml` — обычная ошибка.

**Справочники лежат рядом, отдельными файлами.** Товар несёт только коды:
группа, бренд, серия, единица измерения, статус производства. Названий в
`products.xml` нет ни одного, поэтому парсер читает `groups.xml`, `brands.xml`,
`units.xml`, `series.xml`, `statuses.xml` **из той же папки**, что и товары.
`groups.xml` обязателен — без него категория остаётся числом; остальные
необязательны, без них товар теряет подпись, но не теряется сам. Транспорт
обязан класть все пять файлов в один каталог.

**Разбор потоковый** (`iterparse` + `clear()`): живой `products.xml` весит 112 МБ
и держит 19 643 товара, а собранное целиком дерево — гигабайт с лишним в памяти
воркера. Замерено на настоящем файле: 19 с, пик 65 МБ.

**Решения, принятые по живым данным:**

- **Цена — `retail`.** В выгрузке пять цен; `my` — закупочная цена дилера
  (стабильно 0.55 от retail по всему файлу), её публиковать нельзя.
- **Снятые с производства пропускаются** (`obsolete=-1`, 4399 из 19 643): ровно
  у них нет ни цен, ни остатков. В каталог едут 15 244.
- **Категория — путь по ОСНОВНОЙ группе** (`isMain`), обрезанный до двух уровней
  (`_CATEGORY_DEPTH`). Маппинг категорий идёт по точному пути без наследования
  от родителя, поэтому глубина — это прямо объём ручной разметки: 13 путей на
  первом уровне, 150 на втором, 838 на третьем. Третий уровень у поставщика
  часто не категория, а типоразмер («Заглушки для ARH»). Смена глубины задним
  числом означает переразметку и переимпорт.
- **Неизвестная группа не роняет товар** — `REFERENCE_MISSING`, `blocking=False`:
  справочник отдаёт поставщик, и его отставание от выгрузки не вина товара.
- **Серия — характеристика, не `group_key`.** На серию приходится в медиане 6
  товаров, а в самой крупной 1231: это линейка, а не вариации одной карточки.
- **`is_custom` по статусу производства** 3 «Под заказ» и 9 «Новинка (под
  заказ)» — иначе 1426 товаров выглядели бы как «нет в наличии».
- **Остаток `stock type="free"`; его отсутствие — «под заказ» (`None`), а не 0.**
  Коды единиц в остатках приезжают с ведущими нулями (`unit="006"` против `6` у
  самого товара), поэтому коды справочников нормализуются.
- **Кратности заказа не изобретаем.** Лента стоит за метр и режется бобиной по
  20 м, но поля кратности в платформе нет; норма упаковки едет характеристикой
  «Норма упаковки» («20 м») — так же, как её пишет сам поставщик («Цена за 1 м»).
- **Характеристики ВЫВЕДЕНЫ регулярками** из названия и описания (`_EXTRACTED`),
  потому что в выгрузке нет ни одного `<param>`. Покрытие на живых данных: IP
  69%, напряжение 61%, цветовая температура 42%, мощность 39%, CRI и угол по
  36%. Напряжение и мощность оставлены **сознательно**, хотя у блока питания в
  названии выход (24V), а у светильника сеть (230V), и один фильтр их
  смешивает: 12/24/48 В против 230 В в этой нише ищут постоянно, и
  приблизительный фильтр полезнее отсутствующего, а значение мы пишем ровно то,
  что поставщик написал на коробке. Если менять — то по поведению живых
  пользователей, вычёркиванием двух строк из `_EXTRACTED`. Если поставщик пришлёт файл
  параметров по артикулам (в `series.xml` есть ссылки `param id`, в `groups.xml`
  — `filter id`, а самих значений нам не дали), выведенные надо **заменить**, а
  не смешивать с настоящими.
- **Фотографии — по типу файла**, порядок `_PHOTO_TYPES` (главная первой), до 10
  штук. `draw` (чертёж) и `photo-pack` приезжают с `mime image/*`, но
  фотографиями товара не являются, и первой картинкой такой файл встать не должен.

**Парсер выдаёт админ, и это часть защиты.** Слаг `transistor` внесён в
`_PERSONAL_FEED_SLUGS` (`services/intake.py`), то есть источник с ним создаётся
только компанией, которой парсер выдан через `company_importer_access`
(экран `/admin/importers`). Причина здесь не та, что у форков `sonandsova` и
`apphome_commerceml`: чужой каталог этим парсером просто не прочитается — корень
не тот. Зато сама выгрузка качается **из-под нашего дилерского логина**, лежащего
в секретах сервиса, а слаг приходит в запросе: без проверки прав любая компания
платформы назвала бы его и получила дилерский каталог Arlight, скачанный нашим
аккаунтом. Раз слаг всегда указан явно, `detect_importer_slug` по хосту не нужен
(`_resolve_feed_slug` при явном слаге детект не зовёт), а вот `feed_sniff` нужен:
без него «Проба ссылки» на верную ссылку отвечала бы «незнакомый формат». Корня
`data` для опознания мало — его носят и справочники этой же выгрузки, — поэтому
в начале файла должен найтись ещё и `<product>`.

**Картинки за авторизацией.** Все файловые ссылки ведут на
`assets.transistor.ru/files/v3/sites/file.file?id=…` и без сессии отдают 403,
поэтому одного парсера мало: скачивание фида и скачивание картинок — разные
процессы (планировщик и image-воркер), и куки логина нужны обоим. Логин — POST
на `https://assets.transistor.ru/` с полями `action=POST`, `loginUser`,
`loginPass`; успех виден по куке `authToken` (в анонимном ответе сервер её
гасит). Учётные данные — в секретах (`transistor_login.txt` /
`transistor_password.txt`); в `feed_sources.rules` паролю не место — этот jsonb
уезжает наружу в ответе API.

**Сервер роняет половину подключений, и повтор подключения обязателен.**
`213.87.50.98` (и `assets.`, и сам `transistor.ru`) не принимает примерно
половину TCP-подключений: замерено 6 из 12 на 443 и 5 из 12 на 80, соседние
сайты с той же машины 12 из 12. Логин при этом верный — дошедший вход проходит
за 0,6 с. Браузер беды не видит (параллельные подключения, одно живое держится),
импорт видит: синхронизация — это вход и шесть файлов, семь подключений подряд,
и без повтора все семь проходили примерно раз из 128. Поэтому клиенты к
поставщикам (фид, Tilda, вход, картинки) создаются через
`services/http_connect.py`: `AsyncHTTPTransport(retries=5)` повторяет только
неудавшееся подключение, пока запрос не ушёл — безопасно и для POST входа, — а
`request_timeout` держит подключение отдельно от скачивания (5 с против минут
на 112 МБ). Клиент к api-server и Google Drive этим не обёрнуты: у первого
своя сеть, у второго свои повторы.

**Отказ входа — ветка планировщика, а не общий `except`.** `TransistorAuthFailed`
идёт в `failed` с текстом, `TransistorAuthRetriable` — в `mark_retry`, как
временная ошибка скачивания. Пока они пролетали мимо обеих веток, источник висел
в `queued` («Синхронизация» навсегда), задачи не было, а непогашенная ручная
просьба гнала вход в форму каждый тик.

### Feed card diagnostics

A feed whose rows all hit unmapped categories finishes as `done_with_warnings` and the source is marked `ok` — so the card looked successful while nothing reached the storefront (the rows are written, but with `category_id: null` and `is_public: false`), and the real number lived only in the job's stats. `feed_sources.get`/`list_by_company` therefore expose `pending_category_count`, a subselect reading `stats->>'skipped_pending_category'` from `last_job_id` (no duplicated column: the value already exists in `jobs`, and a copy would need syncing on every status change). The frontend renders it as an amber banner with a link to `/catalog-import/mapping`. The failed-import counterpart is `_zero_written_reason` in `pipeline/apply.py` — the frontend keys the mapping button off the substring «категор» in that text, so keep the word.

`skipped_pending_category` no longer means the row was dropped — it means it was **written and is waiting for a category**. Every row of an unmapped supplier folder is now sent to api-server with `category_id: null` plus `source_category_norm` (the queue's normalized folder key); api-server stores it and shows it in the company's «Ждут категории» tab rather than discarding it. Only rows with no category path at all are still not sent.

### Category Mapping Retention

`category_mappings` paths are seeded on every import (`upsert_pending`, which no longer fills `sample_names` — the queue now carries every unmapped row itself, on the api-server side, so a second copy of example names here is redundant) and used to be kept forever, so a deleted feed left its unmapped categories in the company's list permanently — dozens of dead rows indistinguishable from live ones. `run_cleanup_once` now calls `category_mappings.delete_stale_unmapped(older_than_days=30)`: live paths refresh `last_seen_at` on every sync, so the threshold is safe. Mapped rows (`target_category_id IS NOT NULL`) are **never** deleted regardless of age — they decide where products go, and losing one would silently push its products back to pending on the next sync. Unlike this cleanup, `retarget` (`POST .../category-mappings/retarget`) still resets feed hashes, because it moves existing mappings from one category to another and the next sync must re-run to pick up the new target. It now answers with the **ids** of the rows it moved, not just a count, and api-server stores them in the merge record: a category merge retargets folders onto the merge target, and **reverting** that merge has to put back exactly those folders. Undoing it by target alone ("move everything pointing at the target back to the source") would drag along folders that were mapped to the target all along — nothing distinguishes them. The reverse call is a **separate endpoint**, `POST .../category-mappings/retarget-back`, whose `mapping_ids` is required: pydantic drops unknown fields silently, so an importer from the previous build would have accepted the same call on `/retarget` and moved every folder on the target. On an unknown path it answers 404 and api-server does nothing, which is what makes the deploy window safe in either order. Without the list at all (a merge performed before api-server migration 177) the revert says so in the log and leaves the folders where they are: the next changed feed then pulls the products back to the merge target, so those folders have to be re-pointed by hand. Mapping or unmapping a single folder — `set_target` (`POST .../category-mappings`, now also `POST .../category-mappings/batch` for several folders at once) and `delete_mapping` (`DELETE .../category-mappings/{id}`, which now returns the deleted row instead of an empty body) — no longer reset feed hashes at all: api-server assigns the category itself, by `source_category_norm`, the moment the mapping is saved, so there's nothing left for a re-import to do.

**Race with a running import (accepted).** `resolve_row_categories` reads the folder → category targets once, when the apply starts, and every upsert batch writes the `category_id` it read then. A mapping saved while that import is still running is applied by api-server immediately — and a later batch of the same import can overwrite it with the old target — the previous category. A NULL target never overwrites: api-server's `upsert_import_group` keeps a group's existing category when the row arrives without one, so an import never takes a category away (only returning the folder to the queue does). Without that, products written before `category_mappings` existed — whose folders sat «pending» because the table started empty — would lose their categories on the first sync. It stays overwritten until the next import of *changed* content (an unchanged feed is skipped by hash and writes nothing). Re-saving the same mapping heals it: api-server's assignment is one idempotent `UPDATE` by folder key.

**Transition reset (migration `028`).** Before this change, products of unmapped folders were never written to `mydb`, so a folder pending on deploy day has nothing for api-server to assign a category to. Migration `028_reset_feed_hashes_for_folder_assignment.sql` sets `last_feed_hash = NULL` on every feed source once, so each feed's next sync re-parses and writes those products. It is a migration and not a backfill on purpose: backfills run on every deploy, and re-resetting every hash would re-import every feed after each release.

**Deleting a source takes its folders with it** (migration 027, `category_path_sources`). Thirty days was too long to wait: a company with one live feed of four products was asked to map 295 folders, 294 of them from two feeds it had already deleted, and the queue could not tell them apart. Every validate/apply now records `(company, path, feed_source_id)` for **every** path of the run — mapped ones too, so a folder later returned to the queue is still protected by the feed that brought it; `feed_source_id IS NULL` is a file upload, and `UNIQUE NULLS NOT DISTINCT` keeps it one row. `feed_sources.delete` removes, in the same transaction and **before** the row (the links cascade with it), the unmapped folders linked to that source and to nothing else. A folder seen by another feed or by a file upload stays; so does a folder with no links at all — that is how everything seeded before 027 looks, and whose it is is unknown, so the 30-day threshold still owns it. The migration backfills links from `stats.category_issues` of all jobs of existing sources; folders of sources deleted before 027 cannot be linked and age out as before. `delete_stale_unmapped` also drops links whose folder is gone.

### Выгрузка каталога в шаблон

`POST /import/companies/{company_id}/export` (`services/catalog_export.py`, файл — `importers/xlsx/export.py`) отдаёт каталог компании тем же `.xlsx`, что читает `xlsx`-парсер; наружу его выставляет api-server (`GET /api/import/companies/export`, права там же, контракт `api-server/docs/catalog-export-api.md`). Товары берутся у api-server страницами по id (`/internal/import/products/export`), названия папок — из `category_mappings.source_path_raw`: у товара хранится только ключ. Лист собирает тот же `_write_products`, что и пустой шаблон, в отдельном потоке. Предел — `EXPORT_MAX_ROWS` (= `MAX_PRODUCT_ROWS`, 10 000), больше — 413 с просьбой выбрать меньше категорий.

Главное правило — **файл, загруженный обратно без правок, ничего не меняет**:
- «Категория»: товару, чья категория идёт от папки, — название папки (он и дальше следует за её сопоставлением); товару, которому категорию выбрал человек, и товару без папки — `[#id] Путь`. Папка с «/» в названии (такие бывают у фидов) пишется номером — шаблон режет путь по «/» (`folder_roundtrips`).
- `[#id]` разбирает `v1/common.parse_category_id` в `ProductRow.category_id`; такая строка идёт мимо очереди папок (`resolve_row_categories`) с `category_explicit: true`, годится ли номер — решает api-server. Ячейка, начатая с `[#`, но без номера, — ошибка строки, а не папка.
- «Фото 9» и дальше — когда фото больше восьми; парсер читает любые «Фото N» по номеру (`PHOTO_HEADER_RE`). Характеристика с именем системной колонки пишется с `!`.
- Фото: payload несёт `image_urls`, и при `images_unchanged` задачи на фото не заводятся (`image_tasks._photos_settled`) — кроме черновика, который просят опубликовать: публикует шаг фото. Ссылка на наш бакет, если задача всё же есть, не скачивается — `s3.existing_own_image` отдаёт её как есть вместе с превью; перекачка дала бы тот же снимок под другим ключом и заменила бы набор с пересчётом эмбеддингов.

Пустой шаблон на сайте (`frontend-next/static/templates/catalog-import-template.xlsx`) — это `build_template`; после правки подсказок его надо пересобрать.

### Image Download Decoupling

After a successful apply, the pipeline writes rows to `catalog_import.image_tasks` for products with image URLs. The job enters `downloading_images` status. The image worker (`workers/image_worker.py`, отдельный контейнер на этом же образе) разбирает их из стрима `catalog_import:images`.

#### Прочитанное сообщение стоит дороже непрочитанного

Три правила очереди фото, и все три куплены одним простоем на двое суток
(18–19 сентября 2026: выкат уронил api-server на минуту, встали 129 371 задача
семи компаний).

- **Из обработки нельзя выйти, не подтвердив сообщение.** `RetriableError`
  задумывался как «оставить в pending, вернётся само» — и это работает ровно
  наоборот. `claim_or_read` разбирал pending раньше новых, поэтому шестнадцать
  сообщений, которые не удавалось довести, крутились по кругу каждые десять
  секунд, а до ста тысяч непрочитанных воркер не доходил вовсе. Теперь
  `_defer_completion` подтверждает сообщение и ставит задачу в хвост стрима.
- **Разбор pending — не каждый круг.** `claim_or_read(claim_first=...)`,
  `IMAGE_WORKER_CLAIM_EVERY` — один круг из двадцати. Даже сообщение, которое
  не подтверждается никогда, теперь стоит двадцатой доли пропускной
  способности, а не всей очереди.
- **Пока api-server молчит, новых сообщений не берём.** `workers/api_gate.py`:
  первая же неудача доводки закрывает ворота, проба `/health` с нарастающей
  паузой открывает их обратно. Выкат перезапускает api-server, и без ворот
  воркер за эти секунды успевал испортить себе очередь. Ворота же проверяются
  и на старте контейнера — он поднимается вместе с api-server.

У доводки свой счётчик попыток, `completion_attempt` (миграция 032). `attempt`
считает закачки, и задача, скачавшаяся с первого раза, не должна выглядеть
проблемной из-за чужой недоступности; без счётчика доводка повторялась бы
вечно.

#### Под локом товара — только соединение лока

`_completion_lock` держит соединение пула в открытой транзакции на всё время
доводки. Попросить внутри него второе соединение из того же пула — значит
однажды повиснуть: 20 сентября 2026 четыре доводки заняли локами все четыре
соединения и ждали пятое для `job_changed_products`. Ожидание в asyncpg без
таймаута, поэтому воркер не падал и не писал ошибок — сутки очередь фото стояла
у всех компаний, а сверка не срабатывала, потому что главный цикл ждал слота.
Теперь под локом только ставится отметка (`_ProductChanges`), а пишет её
`_run_completion_actions` в `finally`, вернув соединение, — и на откате тоже.
Пул считается от параллельности (`image_worker._pool_size`), а не константой.
Тест: `test_completions_do_not_deadlock_when_every_connection_holds_a_lock`.

#### Сколько стоит загрузка фото серверу

Замер 21.09.2026 (Prometheus, хост 4 ядра / 4,1 ГБ; окно без воркера против
4 задач): CPU хоста 25% → 88%, load1 1,4 → 6,7, p50 сайта 51 → 214 мс, p95
118 → 931 мс. Из ~2,5 ядра добавки: **visual-search 1,25** — api-server
ставит эмбеддинг на каждое прикреплённое фото (`embed_enqueue.py`), —
воркер 0,6, Postgres +0,36, api-server +0,1. Поэтому параллельность
(`IMAGE_WORKER_CONCURRENCY`, 4 в compose) упирается в CPU хоста, а не в
воркер: больше задач — не быстрее, а медленнее сайт.

Postgres-часть была почти целиком вопросом «не последнее ли это фото»: после
каждого фото считалась полная сводка по прогону (62 тысячи строк).
Теперь сначала `job_has_unfinished_image_tasks` — EXISTS по частичному
индексу (миграция 033), — и полная сводка считается только у последних фото.

#### Длина каталога ничего не решает: очередь сверяется с базой

У стрима `maxlen=100_000`, и XADD вытесняет самые старые записи —
непрочитанные в том числе. Каталог на шестьдесят тысяч фотографий, залитый
поверх недокачанного, выбивал остаток предыдущего: задачи оставались
`pending` навсегда, прогон — навсегда в `downloading_images`. Так осиротели
29 351 задача.

Чинится не размером очереди, а тем, что источник правды — база.
`workers/image_reconcile.py` собирает `pending` у прогонов в
`downloading_images` и ставит их заново.

**Звать сверку можно ровно в одном месте: когда `claim_or_read` вернул None.**
Пустой стрим и `pending` в базе несовместимы — будь запись на месте,
XREADGROUP бы её отдал. Пока очередь разбирается, задача может честно ждать
своей очереди часами, и сверка приняла бы её за потерянную. Поэтому она висит
на простое, не чаще `IMAGE_RECONCILE_EVERY_S`, и поставленные задачи метит
через `updated_at`, чтобы не собрать их следующим кругом. Вытеснит снова —
состарятся и вернутся сами.

`IMAGE_RECONCILE_STALE_S` — только окно на гонку между выдачей сообщения и
взятием аренды. Дубль и так безвреден: повторная выдача упирается в живую
аренду и уходит ни с чем.

#### Очередь идёт по товарам, а не по номеру фото

`list_pending_image_tasks` сортирует `created_at, product_id, sort_order, id`.
`product_id` здесь обязателен: все задачи прогона пишутся одной транзакцией,
`created_at` у них совпадает, и без него главным ключом оказывался
`sort_order` — воркер качал первые фото всего каталога, потом вторые. А фото
прикрепляются к товару, только когда готовы все его картинки
(`_product_images_are_uploaded`), поэтому товар с четырьмя фото ждал четырёх
полных проходов. Прогон на 15 273 товара так оставил 16 494 файла в S3
непривязанными.

### Журнал действий api-server

Каждый вызов записи (`upsert-batch`, `images-batch`, `publish-if-ready`,
`finalize`) несёт `job_id` и `feed_source_id`: по ним api-server пишет в журнал,
какой прогон что поменял у товара. В конце каждого apply, при любом исходе,
`run_apply` отправляет итог задачи (`_report_job` → `POST
/internal/import/jobs/report`): числа берутся из уже записанной задачи, одна
попытка без повторов, сбой только в лог — отчёт не часть импорта.

Созданные прогоном товары api-server поштучно не пишет, итог по ним один. Чтобы
первые фото и первая публикация нового товара тоже не легли в журнал тысячами
строк, задача на фото помнит `product_created` (миграция 029, из статуса upsert
`created`), и image-воркер передаёт его как `new_product`. Задачи, заведённые до
миграции, считаются задачами существующих товаров: лишняя строка в журнале, а
не потерянная.

Порядок выкладки: сначала api-server (он принимает запросы и без новых полей),
потом импортёр с миграцией.
