# Catalog Importer

Минимальный каркас сервиса для импорта каталогов товаров в BuildShop.

## Поддерживаемые источники

Импорт Excel `.xlsx` (загрузка файла) и **YML-фиды по URL** (Yandex Market
Language) с периодической авто-синхронизацией: компания регистрирует ссылку на
фид и интервал обновления, планировщик внутри воркера раз в тик качает «созревшие»
фиды, по sha256 пропускает неизменённые и ставит validate→apply автоматически.
Пропавшие из фида товары `api-server` помечает `deleted_at` (soft-delete), а не
удаляет жёстко. CSV-импортеры устарели и вынесены за рамки.

`catalog-importer` владеет файлами импорта, статусом задач, командами Redis Streams
и схемой `catalog_import`. Он не пишет напрямую в бизнес-таблицы товаров, категорий,
атрибутов и изображений — они остаются под управлением `api-server`.

## Процессы

Запуск API:

```bash
uvicorn main:app --host 0.0.0.0 --port 8005
```

Запуск каркаса воркера:

```bash
python -m catalog_importer.workers.import_worker
```

Запуск воркера изображений:

```bash
python -m catalog_importer.workers.image_worker
```

Запуск миграций базы данных:

```bash
python -m catalog_importer.migrations
```

## Configuration

В отличие от `api-server`, этот сервис **читает `.env` автоматически**
(`config.py` → `SettingsConfigDict(env_file=".env")`). Для локальной разработки:

```bash
cp .env.example .env   # затем заполнить под себя
```

Каждое значение разрешается в порядке: переменная окружения / `.env` →
`*_FILE` (Docker secrets) → каталог `secrets/` → дефолт из `config.py`.

**Секреты:** локально dev-секреты (пароль dev-БД, dev-токен) кладутся прямо в
`.env` (он в `.gitignore`); на проде секреты берутся из Docker secrets через
`*_FILE`-переменные или каталог `secrets/`, а не из `.env`. Полный справочник
переменных с дефолтами — в [`.env.example`](.env.example).

Настройки базы данных используют те же имена переменных окружения, что и `api-server`:

- `DB_HOST`
- `DB_PORT`
- `DB_USER` или `DB_USER_FILE`
- `DB_PASSWORD` или `DB_PASSWORD_FILE`
- `DB_NAME` или `DB_NAME_FILE`

В Docker `catalog-importer` использует отдельные от `api-server` секреты
`DB_USER_FILE` и `DB_PASSWORD_FILE`, тогда как `DB_NAME_FILE` может указывать на
общий секрет с именем базы. Строка подключения к PostgreSQL собирается в коде из
этих настроек.

Остальные настройки:

- `REDIS_URL`
- `API_SERVER_URL`
- `API_SERVER_ADMIN_TOKEN`
- `API_SERVER_ADMIN_TOKEN_FILE`
- `IMPORT_STREAM_NAME`
- `WORKER_CONSUMER_GROUP`
- `UPLOAD_DIR`
- `MAX_UPLOAD_MB`
- `WORKER_LEASE_TTL_S` (default `120`)
- `WORKER_HEARTBEAT_S` (default `40`)
- `WORKER_RECLAIM_IDLE_MS` (default `300000`)
- `WORKER_MAX_ATTEMPTS` (default `3`)
- `API_BATCH_SIZE` (default `200`)
- `API_BATCH_TIMEOUT_S` (default `60`)
- `MEDIABUCKET_ADDR` (default `127.0.0.1:50051`)
- `IMAGE_WORKER_CONSUMER_GROUP` (default `catalog-importer-image-workers`)
- `IMAGE_WORKER_RECLAIM_IDLE_MS` (default `10000`)
- `IMAGE_WORKER_CONCURRENCY` (default `4`)
- `IMAGE_DOWNLOAD_TIMEOUT_S` (default `20`)
- `IMAGE_DOWNLOAD_MAX_MB` (default `20`)
- `IMAGE_UPLOAD_BUCKET` (default `products/imports`)

## Import API

- `POST /import/validate` загружает файл `.xlsx` для валидации в режиме dry-run.
- `POST /import/apply` применяет завершённую задачу валидации. Прямой apply по
  файлу отключён; сначала запустите validate и передайте его `job_id`.
- `GET /import/status/{job_id}` возвращает статус задачи и позицию в очереди.
- `GET /import/uploads/active` возвращает неархивированные задачи, статус которых
  не `done`.
- `GET /import/uploads/completed` возвращает успешные apply-задачи и
  архивированные проваленные задачи.
- `POST /import/uploads/{job_id}/archive` скрывает проваленную задачу из активных
  загрузок.
- `DELETE /import/jobs/{job_id}` удаляет задачу из очереди в Redis Stream и БД.

Детали запросов и ответов описаны в `docs/import-api.md`. Обработка воркером
относится к NEC-305.

## Worker

Воркер `catalog_importer.workers.import_worker` обрабатывает задачи
импорта из Redis Stream `catalog_import:imports`:

- `validate` фаза: парсит xlsx, проверяет категории и товары через api-server
  в режиме `validate`, переводит job в `awaiting_apply` или `failed`.
- `apply` фаза: повторно парсит файл, апдейтит категории и товары в режиме
  `apply`, пишет image candidates в `catalog_import.image_tasks` и финализирует.
  Терминальный статус: `done` / `done_with_warnings` / `downloading_images`
  (если есть фото) / `failed`.

Запуск (1 процесс на реплику):

````bash
uv run python -m catalog_importer.workers.import_worker
````

Worker:
- держит DB lease в `catalog_import.jobs.lease_expires_at` с heartbeat;
- использует `pg_advisory_xact_lock` per `company_id` (одна компания —
  одна задача в момент времени, разные компании параллельно);
- подбирает зависшие сообщения через `XAUTOCLAIM` после `WORKER_RECLAIM_IDLE_MS`;
- ограничивает попытки `WORKER_MAX_ATTEMPTS`.

## Разработка

Установка зависимостей и запуск тестов через `uv`:

```bash
uv sync
uv run pytest
```

Интеграционные тесты PostgreSQL/Redis включаются только при заданном `DB_HOST`
(см. `tests/conftest.py`). Без него `uv run pytest` пройдёт, gracefully
пропустив тесты, которым нужны БД/Redis. Минимальный набор для прогона с
реальной БД — в секции «Тесты» файла [`.env.example`](.env.example).
