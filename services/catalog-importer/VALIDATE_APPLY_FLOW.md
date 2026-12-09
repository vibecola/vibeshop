# Validate and Apply Flow

Этот документ фиксирует текущий flow импорта товаров в `catalog-importer`: как работает validate, apply, Redis, `api-server`, `image_tasks` и публикация товаров.

## Scope

Первый этап принимает только Excel `.xlsx`.

Не поддерживаются:

- CSV;
- ZIP;
- локальные фото;
- скачивание фото самим import worker.

`catalog-importer` владеет:

- загрузкой файла импорта;
- Redis Stream командами;
- таблицами `catalog_import.*`;
- статусами import job;
- созданием `catalog_import.image_tasks`.

`api-server` владеет:

- категориями;
- товарами;
- группами товаров;
- атрибутами;
- бизнес-таблицами изображений;
- правилами публикации;
- индексацией.

## Main Data Model

### `catalog_import.jobs`

Одна запись описывает одну validate или apply задачу.

Ключевые поля:

- `id` - UUID job.
- `company_id` - компания.
- `phase` - `validate` или `apply`.
- `status` - статус job.
- `step` - текущий внутренний шаг worker.
- `file_path` - путь к сохраненному `.xlsx`.
- `importer_slug` - текущий parser, сейчас `xlsx`.
- `parent_job_id` - ссылка apply job на validate job.
- `delete_missing` - удалять товары компании, которых нет в файле.
- `stats` - итоговая сводка.
- `worker_id` - worker, который держит lease.
- `lease_expires_at` - срок lease.
- `attempt` - количество попыток обработки job.

### `catalog_import.image_tasks`

Одна запись описывает одно фото, которое нужно будет скачать future image worker.

Ключевые поля:

- `id` - UUID image task.
- `job_id` - apply job, из которой пришло фото.
- `company_id` - компания.
- `product_id` - товар в `api-server`.
- `source_url` - URL фото из Excel.
- `sort_order` - порядок фото внутри товара.
- `publish_after_upload` - нужно ли попытаться опубликовать товар после загрузки всех его фото.
- `status` - `pending`, `running`, `done`, `failed`.
- `attempt` - количество попыток обработки фото.
- `worker_id` - image worker, который держит lease.
- `lease_expires_at` - срок lease image task.
- `error_text` - последняя ошибка.

Unique key:

```text
(job_id, product_id, source_url)
```

Повторный apply replay не должен плодить дубли image tasks.

## Redis Streams

### Import stream

Stream:

```text
catalog_import:imports
```

Consumer group:

```text
catalog-importer-workers
```

Payload:

```text
job_id=<uuid>
phase=validate|apply
company_id=<int>
```

Этот stream читает `catalog_importer.workers.import_worker`.

### Image stream

Stream:

```text
catalog_import:images
```

Consumer group:

```text
catalog-importer-image-workers
```

Payload:

```text
image_task_id=<uuid>
job_id=<uuid>
company_id=<int>
```

Redis содержит только ссылку на задачу. URL, `product_id`, `publish_after_upload`, статус, попытки и lease лежат в Postgres.

Одна запись Redis означает одно скачивание одного фото.

## Validate Request Flow

Endpoint:

```http
POST /import/validate
```

Body:

- `company_id`;
- `.xlsx` file;
- optional `importer_slug`.

Flow:

1. API проверяет, что файл имеет расширение `.xlsx`.
2. API проверяет доступ к компании через `api-server`:

```http
GET /internal/import/companies/{company_id}/access
X-Admin-Token: <token>
```

3. API определяет importer slug:
   - explicit `importer_slug`;
   - `catalog_import.company_settings.custom_importer_slug`;
   - fallback `xlsx`.
4. API сохраняет файл в `UPLOAD_DIR`.
5. API создает `catalog_import.jobs`:

```text
phase=validate
status=queued
```

6. API кладет сообщение в Redis `catalog_import:imports`.
7. Клиент получает `202` с `job_id`.

## Validate Worker Flow

Worker читает `catalog_import:imports` через consumer group.

Перед обработкой worker захватывает job в БД:

```text
status=running
step=parsing
worker_id=<consumer_id>
lease_expires_at=now()+WORKER_LEASE_TTL_S
attempt=attempt+1
```

Heartbeat продлевает `lease_expires_at`.

Дальше validate worker:

1. Парсит `.xlsx`.
2. Собирает уникальные категории.
3. Отправляет категории в `api-server`:

```http
POST /internal/import/categories/resolve-batch
mode=validate
```

4. Мапит строки Excel в product payload.
5. Отправляет товары в `api-server`:

```http
POST /internal/import/products/upsert-batch
mode=validate
```

6. `api-server` только валидирует payload, product/category writes делать не должен.
7. Worker собирает summary.

Итог:

- если структурные ошибки или нет валидных строк: `status=failed`;
- если validate успешен, но есть warnings/errors по отдельным строкам: `status=awaiting_apply`;
- если validate полностью чистый: `status=awaiting_apply`.

Validate не создает товары и не создает `image_tasks`.

## Apply Request Flow

Endpoint:

```http
POST /import/apply
```

Текущий режим: apply запускается по готовой validate job.

Body:

- `job_id` validate job;
- `delete_missing`.

Flow:

1. API ищет validate job.
2. Проверяет:
   - `phase=validate`;
   - `status=awaiting_apply`;
   - apply child еще не создан;
   - файл validate job еще существует.
3. API повторно проверяет доступ к компании через `api-server`.
4. API создает новую `catalog_import.jobs`:

```text
phase=apply
status=queued
parent_job_id=<validate_job_id>
delete_missing=<request value>
```

5. API кладет сообщение в Redis `catalog_import:imports`.
6. Клиент получает `202` с apply `job_id` и `validate_job_id`.

## Apply Worker Flow

Apply worker тоже читает `catalog_import:imports` и захватывает job через DB lease.

Дальше apply worker:

1. Повторно парсит тот же `.xlsx`.
2. Собирает уникальные категории.
3. Отправляет категории в `api-server`:

```http
POST /internal/import/categories/resolve-batch
mode=apply
```

4. `api-server` в apply режиме может создать/сопоставить категории и вернуть `category_id`.
5. Worker мапит строки Excel в product payload.
6. Worker отправляет товары batch'ами в `api-server`:

```http
POST /internal/import/products/upsert-batch
mode=apply
```

7. `api-server` создает или обновляет товары.
8. `api-server` возвращает per SKU result:

```text
status=created|updated|error
product_id=<int|null>
errors=[]
```

9. Worker по успешным строкам с `product_id` создает `catalog_import.image_tasks`.
10. Worker кладет pending image tasks в Redis `catalog_import:images`.
11. Если `delete_missing=true`, worker вызывает finalize:

```http
POST /internal/import/products/finalize
```

12. Worker строит summary.

Итоговые статусы apply:

- `failed` - ни один товар не был записан.
- `downloading_images` - есть pending `image_tasks`.
- `done_with_warnings` - товары записаны, фото нет, но есть ошибки по отдельным строкам.
- `done` - товары записаны, фото нет, ошибок нет.

## Product Publication Behavior

Import worker сам не публикует товары.

Текущая цепочка:

1. Excel может содержать признак публикации.
2. Parser кладет его в `ProductRow.is_published`.
3. Mapping передает `is_published` в payload для `api-server`.
4. `api-server` при import create все равно ставит товару:

```text
is_published=false
```

5. При import update `is_published` не обновляется.
6. `catalog-importer` использует `ProductRow.is_published` только как `publish_after_upload` для `image_tasks`.

То есть:

```text
Excel says publish=true
  -> product remains draft
  -> image_tasks.publish_after_upload=true
  -> future image worker should publish after all product photos are uploaded
```

Если фото нет, товар остается draft.

Если URL фото есть, apply job уходит в `downloading_images`, а публикация должна произойти позже через image worker.

## Image Task Handoff

После успешного product upsert apply worker создает image task для каждого URL фото.

Insert rule:

- строка Excel должна иметь `image_urls`;
- upsert result должен быть `created`, `updated` или `ok`;
- result должен содержать `product_id`;
- task не должна конфликтовать по `(job_id, product_id, source_url)`.

Redis message создается для каждой pending image task:

```text
image_task_id=<uuid>
job_id=<uuid>
company_id=<int>
```

Почему не кладем URL в Redis:

- Redis не должен быть второй БД;
- retry и idempotency проще через Postgres;
- если message задублировался, worker сверяется с `image_tasks.status`;
- если worker умер, задача восстанавливается по lease.

## Image Worker Lease Model

Полного скачивающего image worker пока нет.

Сейчас реализован skeleton обработки image message и DB lease primitives.

При получении Redis message будущий image worker должен:

1. Прочитать `image_task_id`.
2. Попытаться захватить задачу в БД:

```text
status=running
worker_id=<consumer_id>
lease_expires_at=now()+10 seconds
attempt=attempt+1
```

3. Если задача не захвачена:
   - если в БД `status=running` и lease еще живой, Redis message не ack'ается;
   - если задача уже terminal, Redis message ack'ается и пропускается.
4. Пока идет скачивание/загрузка, heartbeat продлевает lease каждые 3 секунды.
5. При успехе:

```text
status=done
lease_expires_at=null
worker_id=null
finished_at=now()
Redis XACK
```

6. При retriable error:

```text
status=pending
lease_expires_at=null
worker_id=null
error_text=<error>
XADD new retry message
XACK old message
```

7. При final error:

```text
status=failed
lease_expires_at=null
worker_id=null
error_text=<error>
finished_at=now()
Redis XACK
```

Если worker умер:

- Redis message остается pending, потому что `XACK` не был сделан.
- DB lease перестает продлеваться.
- После `lease_expires_at` другой worker может reclaim'ить задачу.
- Source of truth остается `catalog_import.image_tasks`.

## Future Image Worker Responsibilities

Следующий этап должен реализовать реальное скачивание фото.

Минимальный expected flow:

1. Получить task по `image_task_id`.
2. Проверить URL:
   - scheme `http`/`https`;
   - SSRF protection;
   - timeout;
   - size limit;
   - content-type image.
3. Скачать файл.
4. Загрузить файл в S3 (`clients/s3.py`) — URL сохраняется абсолютным.
5. Прикрепить фото к `product_id` с учетом `sort_order`.
6. Отметить image task `done`.
7. Проверить, все ли image tasks для `(job_id, product_id)` завершены.
8. Если все фото загружены и хотя бы одна task имеет `publish_after_upload=true`, попросить `api-server` опубликовать товар.

Публикацию должен решать `api-server`, не image worker напрямую.

Минимальные условия публикации:

- товар не удален;
- есть цена;
- есть хотя бы одно успешно загруженное фото;
- `publish_after_upload=true`;
- все обязательные правила публикации `api-server` выполнены.

## Failure and Recovery Rules

### Import worker

Import worker защищен двумя механизмами:

- Redis Stream consumer group;
- DB lease в `catalog_import.jobs`.

Если import worker умер:

- Redis message остается pending;
- lease в `catalog_import.jobs.lease_expires_at` истекает;
- другой worker может забрать job;
- attempt увеличится.

### Image worker

Image worker должен использовать:

- Redis Stream consumer group;
- DB lease в `catalog_import.image_tasks`.

Если Redis переотдал message, но DB lease еще живой, новый worker не ack'ает message и не выполняет task.

Если DB lease истек, новый worker может забрать task.

Если task уже `done` или terminal, Redis message ack'ается как устаревший дубль.

## Current Gaps

На текущий момент не реализовано:

- реальное скачивание фото;
- загрузка фото в MediaBucket;
- attach uploaded photo через `api-server`;
- публикация товара после загрузки всех фото;
- отдельный production entrypoint `catalog-importer-image-worker`;
- явный `api-server` endpoint для publish-if-ready batch.

Уже реализовано:

- `.xlsx` validate/apply flow;
- upsert товаров через `api-server`;
- создание `image_tasks`;
- enqueue image tasks в Redis;
- 10 second lease для image tasks;
- heartbeat и reclaim primitives;
- skeleton `process_image_message`.
