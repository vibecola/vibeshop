# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Analytics service for the **Благоустрой** project (erablaga.ru). Tracks views and
events for products, projects, companies, specialists and video posts. All events
are published and consumed exclusively via **Redis Streams** — no HTTP ingestion
endpoints, no direct DB writes in the hot path.

**Go**, like `video-transcoder`. Ported from Python for memory: the worker idles
almost all the time and paying for that idle with an interpreter in prod made no
sense. The port is deliberately literal — parse rules, defaults and the daily
aggregate formulas match the Python version, because the production history was
written by them. Two things were fixed on the way, both described below: PEL
recovery and intra-batch `event_id` deduplication.

## Commands

```bash
go build ./...
go test ./...
go run ./cmd/migrate          # apply migrations
go run ./cmd/worker           # consumer loop
go run ./cmd/worker --once    # one pass and exit (debugging)
```

Run only the relevant test package, not everything, when iterating:
`go test ./internal/store/ -run TestDedupe -v`.

## Architecture

**Transport layer — Redis Streams only.** Producers (api-server) write events with
`XADD`. This service runs a consumer group with `XREADGROUP` + `XACK`. There is no
other ingestion path.

```
cmd/worker/       — analytics-worker binary
cmd/migrate/      — analytics-migrate binary (one-shot)
internal/config/  — env + Docker secrets (*_FILE), .env for local dev
internal/events/  — Event.FromFields: stream record → Event
internal/installs/— Install.FromFields: app-install postback record → Install
internal/activity/— Ping.FromFields: presence ping record → Ping (migration 028)
internal/queue/   — consumer group: EnsureGroups/ReadNew/ReadPending/Claim/Ack
internal/store/   — PostgreSQL writes: events + view_daily
internal/worker/  — main loop, stream→entity_type routing, failure handling
internal/migrate/ — SQL migration runner (advisory lock, forward-only)
migrations/       — SQL files, embedded into the binary via go:embed
```

Stream keys consumed by the worker:
- `analytics:<entity_type>_view` — card views (`product`, `company`, `specialist`,
  `project`, `article`, `video_post`); `entity_type` derived from the stream name;
- `analytics:contacts_click`, `analytics:favorite`, `analytics:cart`,
  `analytics:share` — one stream per action family; here `entity_type` **and**
  `action` ride inside the payload. `share` (migration 014) is the odd one out:
  it applies to every entity type including `video_post`, which is otherwise
  not a valid `/track` entity — opening a video's card isn't `view` (that has
  its own antifraud path via `/video-views`), but sharing one is just a fact
  about the object, same as sharing a product or an article;
- `analytics:impression` — card impressions, same payload-carried shape. One
  stream for every entity type on purpose: a batch comes from the feed, where
  types are mixed, so splitting it by type would mean six `XADD`s instead of one
  and a single batch smeared across six consumer groups;
- `analytics:checkout` — the order funnel: `checkout_started` (entity is the
  *company* whose cart it is — no order exists yet) and `order_created` (entity is
  the order). Orders themselves are **not** copied into analytics: `orders.orders`
  stays the single source of truth for money, and what is collected here is what
  it cannot hold — the surface people came from, and the attempts that never
  became a row;
- `analytics:article_read` — article read sessions (`action=article_read`).
  Payload-carried too, even though its `entity_type` is always `article`: the
  `_view` suffix rule would read the name as an entity called `article_read`,
  and a second name-derivation rule for one case is not worth it;
- `analytics:app_install` — AppMetrica install postbacks, relayed by api-server.
  Not an event at all: parsed by `internal/installs`, written to `app_installs`,
  routed by its own branch before the entity-type rules run (see below);
- `analytics:app_click` — clicks on a company's referral link, published by
  api-server (`POST /api/am-click`) on behalf of the `/r/{ref}` redirect in
  frontend-next. Also not an event: parsed by `internal/clicks`, written to
  `app_clicks`, routed by its own branch (see below).
- `analytics:app_activity` — presence pings: one record per device per minute
  for any api-server request carrying `X-Device-Id`. Not an event either:
  parsed by `internal/activity`, written to `app_activity` (migration 028),
  routed by its own branch, and read only by the audience rollup and the
  "online now" report, where it is unioned with `events` (see below).

The stream list lives in `config.defaultStreams` and must stay in sync with the
producer (`api-server`, `app/routers/analytics.py`): a stream missing here piles
up in Redis until `MAXLEN` and is then silently lost.

**Storage** — PostgreSQL only (DB `analytics`), three tables with three different
keys:

- `events` — raw, source of truth. **Partitioned by month** since migration 011
  (`RANGE (occurred_at)`), kept for `EVENTS_RETENTION_MONTHS`;
- `view_daily` — the storefront and ranking numbers: views, card impressions,
  weighted views, watch time, read depth. Key `(entity, day)`, no `source`;
- `action_daily` (migrations 009, 010) — the funnel: how many times *what*
  happened, *where from*, and how good it was. Key `(entity, day, action, source)`;
  `count`/`counted` plus `watch_time_ms`/`engagement_sum` for quality per source;
- `unique_daily` (migration 010) — reach: distinct devices and distinct logged-in
  users. Key `(entity, day, action)`, filled by a periodic recount, not by the
  ingest path.

`action_daily` exists because the bottom of the funnel (`contacts_click`,
`favorite_*`, `cart_*`) used to live only in the raw table and `view_daily` has no
`source` dimension — so a funnel query needed `events`, and the raw retention
period would have been chosen to serve it. It never needed individual events, only
counts. Migration 010 finished the job: watch time and engagement now have a
per-source home too, so "do people who arrive from a share link watch longer than
people from the feed" survives partition drops as well.

`unique_daily` is a **separate table on purpose**: uniques do not add up. The sum
of three daily unique counts is not the unique count over three days, and a number
like that sitting next to additive counters will eventually be summed by mistake.
Same reason there is no `source` dimension there — one viewer arrives from several
surfaces.

It is also the only aggregate that is **not** written on ingest:
`COUNT(DISTINCT device_id)` cannot be maintained incrementally without an HLL
extension or storing every device id, so `internal/rollup` recounts a few recent
days on a timer (`UNIQUE_ROLLUP_INTERVAL_SECONDS`, lookback
`UNIQUE_ROLLUP_LOOKBACK_DAYS`). The upsert **overwrites** rather than adds — adding
would double the reach on the second pass. The window is several days because the
client's offline queue delivers events up to a day late, and it must stay shorter
than the partition retention, or there will be nothing left to recount from.

After that, what genuinely still needs raw data: fraud analysis, the per-block
retention curve, time-of-day, and following one viewer across events.

Redis holds no analytics counters — transport only.

### App installs (`analytics:app_install`, migration 022)

The one stream whose records did not come from our own app. AppMetrica posts back
to api-server (`GET /api/am-callback`), which republishes the postback here.
Parsed by `internal/installs`, written by `Store.HandleInstalls` into
`app_installs` — **not** through `events`, and routed by its own branch in
`processBatch` before `EntityTypeFromStream` ever sees the stream name.

A separate table because a row here is a record, not an interaction: it has no
`entity_type` and no `action`; its device identifier is AppMetrica's, a different
sequence from our install UUID (merging them would invent a viewer, exactly like
`user_id` vs `account_id` in migration 019); and it must survive
`EVENTS_RETENTION_MONTHS`, being a settlement figure with a partner. No
partitions, no retention sweep.

**Dedup is by `click_id`** (partial unique index) — AppMetrica retries a postback
until it gets a 200, and without a key one install would count once per retry.
Rows without a `click_id` are always written; a reinstall through the same link
is a new click and a new row, because the number being counted is installs, not
devices (`count(DISTINCT device_id)` answers the other question separately).
`company_id` is nullable: an unresolved macro must not cost us the install, only
its source, and such rows land in their own `company_id: null` bucket.

Read side is `POST /internal/reports/installs` (`internal/reports/installs.go`) —
the only report that reads rows rather than a daily aggregate, because there is
no raw table underneath it: `app_installs` *is* the fact table, and a daily
rollup over it would be the same table minus the `device_id` it exists for. Its
`company_ids` filter may be empty, meaning "all companies" — unlike `entity_ids`
elsewhere, where the list *is* the isolation between companies; installs are read
by an admin.

### Referral link clicks (`analytics:app_click`, migration 025)

The denominator to installs. Installs are counted by the postback; clicks on the
link were counted by nobody — AppMetrica aggregates them per tracker, and `ref`
is a foreign passthrough parameter there rather than a dimension. The `/r/{ref}`
redirect in frontend-next records the click on its way to the tracker, through
api-server, and it lands here.

Parsed by `internal/clicks`, written by `Store.HandleClicks`, routed by its own
branch next to installs. Separate from `app_installs` and not merged into it: a
click has no device and no attribution — it is an attempt, not a result — and it
carries a `user_agent`, which an install does not.

**Nothing here joins a click to an install, and nothing can.** Android carries
the company inside Install Referrer with no click object at all (see migration
024), iOS attributes probabilistically. The two are comparable only as cohorts,
with a lag; a conversion computed per row would be noise presented as a result.

`user_agent` is stored raw and unfiltered on purpose. Messenger link previews
walk the link themselves, so some clicks are not people — but a filter written
before looking at the data would cut live traffic too, and a UA normalised to
"bot/not bot" on ingest cannot be reconsidered later. Until that filter exists,
`app_clicks` answers "how many times the link was fetched", not "how many people
came".

Dedup is by `click_uid` (partial unique index), a UUID minted by the redirect:
there are no external retries here, but a batch re-read from pending after a
worker restart would otherwise write every click twice.

Clicks are read back through the installs report, not through one of their own:
`GetInstalls` merges them into `by_company` (`mergeClicks`, unit-tested without
Postgres) and returns a period total. Two things that merge must keep right, and
both have a test: the `company_id: null` bucket stays a single row — installs and
clicks both land in it, and two keys would split it into halves — and a company
with clicks but no installs is appended rather than dropped, because "the link
was handed out and nothing came of it" is the one thing this table can now show.

The report deliberately publishes no conversion figure. Its three blockers are
listed in `src/lib/app-installs.ts`; the short version is that the numerator, the
denominator and the period all disagree with each other.

### Presence pings and sessions (`analytics:app_activity`, migration 028)

Until 028 "online" meant *activity*: a device counted only if it sent an
analytics event in the window, and nothing measured how long people stayed —
the app sends no `app_open`/`session_end` and never will. The second source was
there all along: the app's own HTTP requests. api-server
(`services/app_activity.py`) publishes one ping per device per minute for any
request with `X-Device-Id`; the worker writes it to `app_activity` keyed
`(device_id, minute)` with `account_id`, `platform`, `city_id`, `app_version`,
`is_test`.

**One source expression, everywhere.** `rollup.ActivitySource(from, to)` is the
union of `events` and `app_activity` as `(device_id, minute, user_id,
account_id, platform, city_id, app_version, events)` with the audience filter
(`NOT is_test AND device_id IS NOT NULL`) written once. Every query in
`rollup/online.go` and `reports/online.go` reads that subquery; `events` is
`1` for an event and `0` for a ping so `sum(events)` still counts events, not
requests.

What the rollup adds on top of 026, all nullable (`NULL` = not computed, for
rows older than the migration): `accounts` (distinct mobile accounts — `users`
keeps meaning web-cabinet ids), `active_minutes` (`count(DISTINCT (device,
minute))`, person-minutes; divided by the period's minutes it is the **average
concurrent online**), and per day `sessions`, `session_seconds`,
`session_median_seconds` plus `online_daily_sessions` (duration buckets,
`rollup.SessionBuckets`). A session is a run of a device's active minutes with
gaps under `SessionGap` (30 min); its length is last − first + one minute, so a
lone ping is a one-minute session, not a zero. Sessions belong to the day they
started; `sessionsSQL` reads the day with a `SessionGap` margin on both sides
and keeps only sessions that started inside it. `app_activity` is pruned after
`ActivityRetentionDays` in the same pass that prunes breakdowns; the numbers
derived from it live in `online_*` forever.

Hermetic tests cover parsing and the SQL invariants; `online_integration_test.go`
in `rollup` and `reports` (build tag `integration`, `ANALYTICS_TEST_DSN`) run the
real queries against a migrated Postgres and are skipped by `go test ./...`.

### Reading the aggregates back out (`internal/api`, `internal/reports`)

The worker also runs an HTTP server in its own process: three POST endpoints
under `/internal/reports/` (`summary`, `timeline`, `top`) plus
`/internal/health`. The only reader today is api-server, which turns these
numbers into the company cabinet. The port is not published outside the Docker
network and every report endpoint requires `X-Admin-Token` — the same shared
secret that guards api-server's own `/internal` routes.

**This API does not check permissions and cannot.** Ownership lives in `mydb`,
which is not here; the endpoints answer honestly about any `entity_id` handed to
them. So the caller assembles the id list — it owns the check — and the token is
worth exactly as much as access to the whole analytics dataset.

Why not let api-server read this database directly: the shape of the aggregates
belongs to their owner, and changing it here must not require a coordinated
deploy of two services. The price is one network hop and a second copy of the
DTOs on the other side. It does *not* move the permission check anywhere — that
stays in api-server either way.

The server lives inside the worker process rather than in its own binary: they
share the pool, the config and the logger, and it does little enough that a
separate container would cost more than it weighs. A failing server takes the
process down with it — an API that died quietly would mean a cabinet returning
503 with nothing in the worker's logs.

Three rules baked into `internal/reports`:

- **aggregates only, never `events`.** A report that needs raw rows is a missing
  aggregate column, not a reason to scan partitions;
- **`weighted_views` never leaves.** It is a ranking number; exposing it tells an
  inflater exactly what did not count;
- **the top-N sort is a whitelist.** The value goes straight into `ORDER BY`.

Uniques are computed only when exactly one entity is requested, and returned as
per-day average and max. Summing `devices` across three products is not reach —
a viewer who saw two is counted twice. A true per-period distinct exists only in
the raw table and is a query of a different cost.

### The day boundary (`internal/aggday`, migration 013)

`day` in all three aggregates is cut in **`Europe/Moscow`**, not UTC. Until
migration 013 it was `occurred_at::date`, i.e. the Postgres session timezone —
UTC in the container — and that surfaced as wrong numbers: for a company in
Moscow the day started at 03:00 and Monday evening landed in Sunday. A daily
breakdown like that has nothing to be compared against; "yesterday" means one
thing to the report and another to the person reading it.

The timezone is a **constant, not an env var**. `day` is frozen into the
aggregate row on ingest, so changing the timezone does not change the meaning of
future rows — it makes history incomparable with them. The only way back is a
full recompute from `events`, which is possible only while the raw data is still
there. An env var would invite doing that with a container restart, silently.
One timezone for the whole table, because there is one market; per-company
timezones would mean the aggregate has no common notion of a day and rows of
different objects could not be summed at all.

Two things this does **not** touch: partition bounds (`internal/partitions` cuts
raw data into months for retention, not for reports — a three-hour shift at a
month boundary means nothing there), and aggregate rows for days no longer
present in `events` — there is nothing to recompute them from, so they stay UTC.
That caveat expires by itself once retention outlives the migration date.

The recount window in `internal/rollup` had to move with it. `current_date - N`
is UTC midnight, i.e. 03:00 local, so the oldest day in the window would be
recomputed **without its first three hours** — and since `unique_daily`
overwrites rather than adds, that would replace a correct value with a wrong one.
Hence `aggday.MidnightDaysAgo`.

## Conventions

- Go 1.27, stdlib `log/slog` (JSON to stdout), no `fmt.Println`
- Dependencies: `pgx/v5` (pool + pgtype) and `go-redis/v9`. Nothing else — the
  point of this service is that it is small
- Errors and log messages in **Russian**, like the rest of the project
- Secrets: `<KEY>_FILE` env var pointing at `/run/secrets/...`, local fallback to
  `../../secrets/*.txt`. Bare env var wins over the file (that is what makes local
  `.env` work)
- Env var names are frozen: they are shared with the compose block and were kept
  identical across the Python→Go port. Adding is fine, renaming is not

## Things that are the way they are on purpose

**Day boundary is computed by PostgreSQL** (`occurred_at::date`), never in Go. It
depends on the session `TimeZone`, and computing it here would silently produce a
different day than the entire existing history.

**The daily aggregate groups in SQL**, not per row: `ON CONFLICT DO UPDATE` cannot
touch the same row twice in one statement, and a batch of a hundred views of one
product on one day is exactly that. Bonus: one round-trip instead of a hundred.

**`dedupeByEventID` before the insert.** `ON CONFLICT DO NOTHING` protects the
table but not the aggregate: for a duplicate inside one statement the second row
is skipped and `RETURNING` yields the `event_id` once, yet the "is my id among the
inserted ones" check is a set-membership test that both copies pass. The Python
version had the same hole and it was demonstrated live (a retried session inflated
`impressions`/`views`/`weighted_views`); this is a fix, not a port.

**Ack only after a successful write.** On a whole-batch failure the events are
written one by one, then the pool is pinged: alive → the surviving failures are
data PostgreSQL will never accept (bad JSONB and such) and get dropped with a loud
`ERROR`, because one poisoned event would otherwise block its stream forever; dead
→ only what was written is acked and the rest is re-read as pending.

**`ReadPending` + `XAUTOCLAIM`.** The Python worker read only `">"`, so a batch
that failed to reach Postgres stayed in the PEL forever. Consumer name must stay
stable across restarts (`analytics-<hostname>`) for `ReadPending` to find its own
work — do not randomize it.

**A card impression is `sum(count)`, not `count(*)`** (migration 007). A row is
`(object, batch)`, not a single appearance on screen: the app keeps impressions
in memory and sends one row per object with the number of appearances inside, so
a viewer who scrolls back and forth arrives as `count=3` and the daily counter
must grow by three. Missing or non-positive `count` means one, never zero — the
row exists, so the object was on screen at least once.

The counters are their own columns (`card_impressions`, `card_visible_ms`), not
the `impressions` from migration 005: that one belongs to video and means "the
clip started playing". For `video_post` these are different quantities — the card
can sit on screen while the player never starts — and merged into one column they
would stop answering why a shown clip is not watched. There is no anti-fraud
verdict to respect here either: an impression is the *denominator* of CTR, so
inflating it hurts the inflater.

**`action_daily` counts facts, not verdicts.** Every stored event goes in,
including `counted=false` ones, because a funnel whose top floor counts
impressions and whose bottom floor counts anti-fraud verdicts compares two
different things. Weighted and storefront numbers stay in `view_daily`. The one
per-action rule: `impression` contributes `sum(count)`, since one row is a
rolled-up set of appearances — otherwise the funnel's denominator would drift from
`view_daily.card_impressions`. Useful invariant when debugging: summing
`action_daily.count` over all sources for `action='view'` equals
`view_daily.views` for that day — both are written from the same batch in one
transaction.

**Read depth arrives ready-made in `engagement`** (migration 008). The worker
computes nothing here: api-server turns the client's furthest-block index into a
fraction of the article's *text* using a word map of its blocks, and the value is
frozen into the row. Recomputing it later is impossible on purpose — the article
may have been edited since, and the session measured the text as it was.

The column is the one video uses for watch fraction, because it is the same
quantity: quality of the interaction, independent of `weight`. Read sessions that
failed the plausibility check in api-server (5000 words "read" in ten seconds)
arrive with `counted=false` and contribute nothing to `reads`/`read_time_ms`/
`read_depth_sum`, but are still stored — the block where a reader quit is a fact
about the article, and the retention curve is built from exactly those rows.

**Article views are a plain `view`, not their own action** (migration 006). Opening
an article is opening, exactly as for a product, and the metrics stay comparable. A
separate action arrives only with read-depth, where "view" will mean "reached block
N" — a different quantity that must not be mixed with opens. And the event is sent
by the app, not published by api-server from `GET /articles/{ref}`: the event needs
`device_id` and `source`, which a server-side read does not have.

**Numbers in `attributes` are parsed with `json.Number`** so that an integer can
be told from a float: `AttrInt` rejects `3000.0` exactly as the Python version did
(`isinstance(value, int)`), because `watched_ms` is never fractional and a
fractional one means the field came from something other than our producer.

**Migrations are embedded** (`go:embed`), so image and schema cannot drift.
`stripOuterTransaction` removes a file's own wrapping `BEGIN;`/`COMMIT;` — left in
place, that `COMMIT` would commit *our* transaction mid-file and the
`schema_migrations` row would land as a separate, unprotected operation.

## Partitions (`internal/partitions`)

`events` is partitioned by month; the worker runs maintenance once a day
(`PARTITION_MAINTENANCE_INTERVAL_SECONDS`) in its own goroutine: create the next
`PARTITION_AHEAD_MONTHS`, drop everything wholly older than
`EVENTS_RETENTION_MONTHS`, then check the DEFAULT partition.

**The worker, not `cmd/migrate`** — that one is one-shot and runs on deploy only,
so a quiet month would run the partitions out; and dropping old ones needs a
schedule by definition. Not lazy creation before insert either (DDL in the hot
path, races), and not `pg_cron`/`pg_partman` (a Postgres restart or an extension
in the DB image, for one table).

**Months, not days:** 365 partitions a year is a planner cost on every query; 12
is not, and quarterly retention lands on month boundaries exactly.

**Create ahead, then drop.** If a pass dies halfway, inserts still have somewhere
to go. The reverse order could leave the table without a partition for today.

**DEFAULT partition is a safety net** and it is what forced the drop strategy:
`DETACH ... CONCURRENTLY` is rejected while a default partition exists
(SQLSTATE 55000, hit on a live DB). So a stale partition is removed with a plain
`DROP TABLE` — no data scan, a millisecond of ACCESS EXCLUSIVE once a day, which
is far cheaper than removing the default and letting broken maintenance drop
*events* instead of disk space. Rows landing in DEFAULT mean maintenance is
broken, are logged as `WARN`, and have to be sorted out by hand — while it is
non-empty, an overlapping partition cannot be attached at all.

**Uniqueness had to change.** A unique constraint on a partitioned table must
include the partition key, so the primary key became `(id, occurred_at)` and the
retry-dedup index `(event_id, occurred_at) WHERE event_id IS NOT NULL` — still
partial, so the whole stream of plain views stays out of it. `ON CONFLICT` in
`persistEvents` is paired accordingly. Client retries are unaffected
(`occurred_at` comes from a timestamp the client holds in memory), but "same
`event_id`, different time" is no longer rejected by the index.

`UNIQUE_ROLLUP_LOOKBACK_DAYS` must stay shorter than the retention window —
`Validate` enforces it. A wider window would recount days whose partitions are
already gone and overwrite `unique_daily` with zeroes: the reach would not merely
stop being collected, it would be erased after the fact.

## Migrations

Sequential SQL files in `migrations/`, applied by `cmd/migrate` in name order,
each in its own transaction under `pg_advisory_lock` (id `7654321201`, distinct
from api-server's). **Forward-only** — a bad deploy is rolled back by reverting
the image, never by a down-migration. Use the next available number.

`analytics-migrate` runs as a one-shot container and `analytics` waits for its
`service_completed_successfully`, so a broken migration leaves the old worker
running instead of starting a new one against a half-applied schema.

## CI/CD

This service is in the pipeline (`deploy/README.md`). Push to `main` builds the
image in GitHub Actions and ships it to a private GHCR; `deploy/deploy.sh` pulls
it and runs `docker compose up --wait`. Both containers share **one** image —
worker and migrator are two commands over the same build, so they cannot drift
apart. It is **built and deployed only when `services/analytics/` changed**
(`.github/workflows/changes.yml`), except that shared files
(`docker-compose*.yml`, `deploy/`, workflows) rebuild everything.

`analytics` deploys **before** `api-server` — a separate `up --wait` pass, in
that order — because api-server reads reports from here over HTTP and a route
that doesn't exist yet is a 503 on the company dashboard. That is also why the
compose service has a healthcheck on `GET /internal/health`: without it `--wait`
would call the deploy done as soon as the process started.

The gate before all of that is `go vet ./...` + `go test ./...`. Unlike
api-server's suite these are hermetic and take seconds, so they genuinely block
a red deploy — keep them that way (no DB, no Redis, no network in tests).

## Redis connection

| Environment | URL |
|---|---|
| Local | `redis://localhost:6379/0` |
| Docker | `redis://redis:6379/0` (db 0, shared with api-server) |

Use db `0` — a stream is only visible in the DB where it was created, so the
consumer has to sit where the producers write. Glitchtip uses db `1`.
