# AGENTS.md

Guidance for Codex and other coding agents working in `services/api-server`.

## Service Summary

This is the BuildShop API service. It is a FastAPI backend for catalog,
companies, products, projects, specialists, orders, imports, OAuth/mobile auth,
photo generation, and search-key issuance.

Core stack:

- Python 3.13+
- FastAPI
- Pydantic v2 / pydantic-settings
- asyncpg with raw PostgreSQL SQL, no ORM
- Redis for sessions/rate-limit/cache support
- Typesense for public listing and full-text search
- gRPC MediaBucket client for file storage
- pytest / pytest-asyncio / httpx for tests
- uv for dependency management

## Common Commands

Run commands from this directory: `services/api-server`.

```bash
# Install dependencies
uv sync

# Run development server
uv run uvicorn app.main:app --reload

# Run all tests
uv run pytest tests/ -v

# Run one test file
uv run pytest tests/test_products.py -v

# Run one test
uv run pytest tests/test_products.py::test_create_product -v

# Run tests with coverage
uv run pytest tests/ --cov=app

# Lint
uv run ruff check .

# Format
uv run ruff format .

# Typesense: create collections and search key
uv run python -m app.typesense.setup_collections

# Typesense: reindex all or selected collections
uv run python -m app.typesense.reindex
uv run python -m app.typesense.reindex --products
uv run python -m app.typesense.reindex --specialists
uv run python -m app.typesense.reindex --catalog
uv run python -m app.typesense.reindex --projects
uv run python -m app.typesense.reindex --companies
```

API docs are dev-only (`ENV=dev`); in production `docs_url`/`openapi_url` are `None`:

- Swagger: `/ghyenfgfk/docs`
- OpenAPI JSON: `/ghyenfgfk/openapi.json`
- ReDoc is disabled
- nginx additionally restricts `location /ghyenfgfk/` to the LAN/VPN allow-list

Health endpoints:

- `/api/health` returns a simple status.
- `/health` checks PostgreSQL, Redis, and MediaBucket.
- Prometheus metrics are exposed at `/metrics`.

## Project Layout

- `app/main.py` - FastAPI app, middleware, startup/shutdown, router registration.
- `app/config.py` - pydantic-settings configuration and secret loading.
- `app/database.py` - asyncpg pool creation.
- `app/redis.py` - Redis client wrapper/pool setup.
- `app/routers/` - HTTP endpoint definitions and auth/rate-limit dependencies.
- `app/services/` - business logic, permissions, orchestration, cache invalidation.
- `app/repositories/` - raw asyncpg data access.
- `app/models/` - Pydantic request/response DTOs and enums.
- `app/typesense/` - Typesense setup, sync, visibility, reindex, transliteration.
- `app/clients/` - external service clients: MediaBucket, DaData, VK ID, Yandex ID.
- `app/utils/` - security, HMAC auth, rate limits, slugging, logging, helpers.
- `migrations/` - sequential manual SQL migrations.
- `tests/` - pytest suite and fixtures.
- `protos/` and `generated/` - MediaBucket protobuf definitions and generated Python code.
- `scripts/` - local maintenance and smoke-test scripts.
- `static/` - mounted at `/static`.

## Architecture Rules

Use the established layered flow:

```text
router -> service -> repository
```

- Routers validate HTTP input, declare dependencies, enforce endpoint-level auth,
  and call services.
- Services contain business rules, permission checks, cache invalidation, external
  sync orchestration, and transaction boundaries when needed.
- Repositories only do database access with parameterized asyncpg queries.
- Models hold Pydantic schemas, enums, and response/request contracts.

Keep dependencies one-way:

- Repositories must not import services.
- Routers should not call repositories directly.
- Shared business behavior belongs in services, not routers.
- Raw SQL belongs in repositories or narrowly scoped migration/maintenance code.

Database conventions:

- PostgreSQL tables use the `mydb.` schema prefix.
- Use asyncpg placeholders: `$1`, `$2`, etc.
- Prefer parameterized queries only.
- Use `async with conn.transaction():` for atomic multi-step writes.
- Add SQL schema changes as a new numbered file in `migrations/`.
- There is no automatic migration runner; migrations are applied manually.

## Configuration

Settings live in `app/config.py`.

Important defaults:

- `ENV=dev` by default.
- Local PostgreSQL default: `127.0.0.1:6532`.
- Local Redis default: `redis://localhost:6379/0`.
- Local Typesense default: `localhost:8108`.
- Local MediaBucket default: `127.0.0.1:50051`.
- `BASE_URL` default: `http://localhost:8002`.

Configuration is loaded from environment variables and `.env` via
pydantic-settings. Sensitive values can also be loaded through `*_FILE` env vars
or from the monorepo-level `secrets/` directory as a local fallback.

Do not hard-code secrets. Relevant secret/config keys include:

- `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `DB_HOST`, `DB_PORT`
- `ADMIN_TOKEN`
- `SERVICE_TOKEN`
- `TEST_TOKEN`
- `TYPESENSE_API_KEY`, `TYPESENSE_SEARCH_KEY`
- `MOBILE_HMAC_SECRET`
- `CAP_SITE_KEY`, `CAP_SECRET_KEY`
- `DADATA_API_KEY`
- `VK_APP_ID_IOS`, `VK_APP_ID_ANDROID`
- `YANDEX_CLIENT_ID`, `YANDEX_CLIENT_SECRET`
- `SENTRY_DSN`

## Auth And Security

Main web auth:

- Session-based auth uses opaque tokens, not JWT.
- Access tokens live in Redis and expire after `ACCESS_TOKEN_EXPIRE_MINUTES`.
- Refresh tokens are SHA-256 hashed and stored in `mydb.sessions`.
- Refresh rotation is enforced; reuse should revoke sessions.
- Passwords are hashed with Argon2.
- Roles include `specialist`, `admin`, and `company`.
- Admin registration/privileged actions use `ADMIN_TOKEN` where required.

Mobile auth:

- Mobile public endpoints use HMAC headers: `X-Timestamp` and `X-Signature`.
- HMAC secret is `MOBILE_HMAC_SECRET`.
- The timestamp window and nonce handling are implemented in auth utilities.
- Mobile OAuth is mounted under `/api/mobile`.

Service/internal access:

- `/internal` routes are mounted without the `/api` prefix.
- Internal routes are protected by `X-Admin-Token`.
- `X-Service-Token` grants machine-to-machine access for selected admin flows and
  can bypass captcha where explicitly supported. It is refused over the internet
  (NEC-577): nginx returns 403 on the header, and api-server rejects it when proxy
  headers are present. On prod use an ssh tunnel to the host's `127.0.0.1:8000`.
- `X-Test-Token` is read-only and authorizes only `GET /admin/articles/{id}`;
  it is meant to be shared outside the team, unlike `X-Service-Token`.

Rate limiting:

- slowapi is configured in `app/main.py`.
- Auth-sensitive routes commonly use rate-limit decorators.

## Search And Typesense

Typesense is the source for public list/search experiences. The API generally
serves object detail and scoped search keys; the frontend can query Typesense
directly with short-lived scoped keys.

Collections are defined in `app/typesense/setup_collections.py`.

Known collections include:

- `products`
- `specialists`
- `catalog`
- `projects`
- `companies`
- `popular_queries`

Visibility logic lives in `app/typesense/visibility.py`.

General visibility rules:

- Products are public when product, company, and verification flags allow it.
- Projects require active/published visibility.
- Specialists require active/verified visibility.
- Companies require published/verified visibility.
- Catalog entries require active visibility.

Important conventions:

- Product `search_attributes` are JSONB.
- Russian attribute labels are indexed as transliterated `attr_*` fields.
- Mapping helpers live in `app/typesense/transliterate.py`.
- Typesense sync is typically fire-and-forget via `asyncio.create_task()` and
  should not be awaited in the request path unless an endpoint explicitly needs it.
- If Typesense data is wiped, recreate collections/search key with
  `uv run python -m app.typesense.setup_collections`.

## File storage — S3

Media storage is integrated through `app/clients/s3.py` (aioboto3, direct to
Yandex Object Storage). The former MediaBucket gRPC service is gone — do not
reintroduce it. Image processing lives in `app/utils/image_processing.py`.

## gRPC (visual-search)

The only remaining gRPC integration is `app/clients/visual_search.py`.

Protobuf files:

- Source proto: `protos/visual_search.proto`
- Generated code: `generated/visual_search_pb2.py`,
  `generated/visual_search_pb2_grpc.py`

After regenerating protobuf code, verify imports in
`generated/visual_search_pb2_grpc.py`. Some `grpc_tools.protoc` versions
generate:

```python
import visual_search_pb2 as visual__search__pb2
```

It should be:

```python
from generated import visual_search_pb2 as visual__search__pb2
```

## Feature Areas

Main routers currently cover:

- users and session auth
- companies
- products and product groups
- categories, attributes, rooms, cities
- specialists and specializations
- projects and project plans/images
- favorites
- imports and internal import integration
- search key issuance and search logging
- upload/editor images
- customer/company orders
- mobile OAuth
- mobile photo generation
- onboarding analytics
- address suggestions
- visual search
- admin operations

When adding a feature, follow the existing vertical slice:

1. Pydantic schemas in `app/models/`.
2. Data access in `app/repositories/`.
3. Business logic in `app/services/`.
4. Endpoint wiring in `app/routers/`.
5. Router registration in `app/main.py` if this is a new router.
6. Migration in `migrations/` if storage changes.
7. Focused tests in `tests/`.

## Testing Guidance

Pytest config:

- `pytest.ini` sets `pythonpath = .`, `testpaths = tests`, and timeout `30`.
- The `e2e` marker is reserved for end-to-end tests against a real API process.

Typical tests use:

- `pytest-asyncio`
- `httpx.AsyncClient`
- dependency overrides for FastAPI
- mocked pools/connections with `AsyncMock`

Before finishing a non-trivial change, run at least the focused tests for the
touched area. For shared service/repository/security changes, run the full suite
when feasible:

```bash
uv run pytest tests/ -v
```

## Code Style

- Follow existing local patterns before adding new abstractions.
- Keep user-facing messages in Russian.
- Keep service logic out of routers.
- Keep SQL parameterized and schema-qualified with `mydb.`.
- Use Pydantic v2 patterns.
- Use async functions consistently across router/service/repository layers.
- Keep cache invalidation close to the business operation that changes data.
- Do not introduce new dependencies unless the existing stack cannot reasonably
  handle the requirement.
- Ruff config uses line length `100` and lint rules `E`, `F`, `I`, `UP`.

## Product/API Conventions

- Consider whether `city_id` is needed for marketplace/multi-city behavior.
- Slugs are generated with Cyrillic-to-Latin transliteration and uniqueness
  suffixes in `app/utils/slug.py`.
- Static files are served from `/static`.
- Public listing/search should usually go through Typesense instead of new list
  endpoints for products, specialists, companies, or projects.
- Detail endpoints remain in the API.

## Background Work And Observability

Startup in `app/main.py` creates:

- PostgreSQL connection pool
- Redis client
- VK ID and Yandex ID clients
- MediaBucket gRPC client
- Typesense search-key initialization
- daily session cleanup task
- daily hard-delete cleanup for accounts past the grace period

Observability:

- Sentry/GlitchTip is configured through `SENTRY_DSN`.
- Prometheus metrics are exposed with `prometheus-fastapi-instrumentator`.
- Access logs use real client IP after `ProxyHeadersMiddleware`.
- `ProxyHeadersMiddleware` trusts `172.16.0.0/12`.

## Existing Docs

Useful local references:

- `CLAUDE.md` - older Claude-oriented agent guidance.
- `README.md` - human-facing service overview; some sections may be stale.
- `DOCUMENTATION_COMPLETE.md` - broader generated documentation.
- `mediabuket_usage.md` - MediaBucket usage notes.
- `AVAILABLE_SKILLS_RU.md` - project-specific skill notes.

Prefer current code/config over older prose when docs disagree.
