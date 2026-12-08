# API управления синонимами Typesense

Документ для подключения административного web-интерфейса к API синонимов.

API хранит синонимы в PostgreSQL и синхронизирует их с Typesense v30 через
`synonym_sets`. Для каждой коллекции используется отдельный набор с именем
`{collection}_synonyms_index`; backend создаёт и связывает его с коллекцией
автоматически.

## Быстрый старт

- Базовый путь: `/api/admin/typesense/synonyms`.
- Все эндпоинты требуют пользователя с ролью `admin`.
- Browser frontend должен отправлять session cookie:
  `fetch(url, { credentials: "include" })`.
- Для запросов с телом используется `Content-Type: application/json`.
- `X-Service-Token` предназначен только для доверенных backend-сервисов. Нельзя
  хранить или отправлять этот токен из браузерного приложения. Через интернет он
  не работает вовсе (NEC-577): на проде — только ssh-туннелем к api-server.

Пример создания двунаправленного набора:

```http
PUT /api/admin/typesense/synonyms/products/sofa
Content-Type: application/json
Cookie: access_token=<http-only cookie>
```

```json
{
  "value": {
    "synonyms": ["диван", "софа"],
    "locale": "ru"
  }
}
```

## Авторизация и CORS

После обычного входа backend устанавливает HttpOnly cookie `access_token`.
JavaScript не должен и не может читать её напрямую. Браузер приложит cookie,
если запрос выполнен с `credentials: "include"`.

```ts
const response = await fetch(
  `${API_URL}/api/admin/typesense/synonyms/products?source=both`,
  {
    credentials: "include",
  },
);
```

Если frontend и API находятся на разных origin:

1. origin frontend должен присутствовать в `CORS_ORIGINS` backend;
2. у запроса должен быть `credentials: "include"`;
3. cookie должна соответствовать требованиям окружения по `Secure` и SameSite.

Типовые ответы авторизации:

| Код | Значение |
|---|---|
| `401` | Нет действующей пользовательской сессии |
| `403` | Пользователь авторизован, но не имеет роли `admin` |

## Коллекции

Параметр `{collection}` принимает только коллекции, объявленные backend:

- `products`
- `specialists`
- `catalog`
- `projects`
- `articles`
- `companies`
- `popular_queries`
- `search_suggestions`
- `no_hits_queries`

Неизвестная коллекция возвращает `422`.

## Модели данных

### SynonymValue

| Поле | Тип | Обязательное | Описание |
|---|---|---:|---|
| `synonyms` | `string[]` | да | Непустые уникальные строки |
| `root` | `string \| null` | нет | Корневой термин для одностороннего синонима |
| `locale` | `string \| null` | нет | Локаль Typesense; для русского поиска рекомендуется `ru` |
| `symbols_to_index` | `string[] \| null` | нет | Спецсимволы, которые Typesense должен индексировать как есть |

Лишние поля запрещены и приводят к `422`.

Двунаправленный набор не содержит `root` и должен включать минимум два
значения:

```json
{
  "synonyms": ["диван", "софа", "канапе"],
  "locale": "ru"
}
```

Односторонний набор содержит `root`. Значения из `synonyms` используются как
варианты корневого поискового термина:

```json
{
  "root": "смартфон",
  "synonyms": ["айфон", "андроид"],
  "locale": "ru"
}
```

Backend обрезает пробелы по краям строк. Пустые и полностью совпадающие
значения не принимаются.

### SynonymRow

```ts
export interface SynonymValue {
  synonyms: string[];
  root?: string | null;
  locale?: string | null;
  symbols_to_index?: string[] | null;
}

export interface SynonymRow {
  collection: string;
  name: string;
  value: SynonymValue;
  in_db: boolean;
  in_typesense: boolean | null;
  values_match: boolean | null;
}
```

Значение флагов:

| Поле | Описание |
|---|---|
| `in_db` | Запись существует в PostgreSQL |
| `in_typesense` | Запись существует в Typesense; `null`, если Typesense не проверялся |
| `values_match` | Значения совпадают; `null`, если запись отсутствует на одной из сторон |

## Получить список

```http
GET /api/admin/typesense/synonyms/{collection}?source=both
```

Query-параметр `source`:

| Значение | Описание |
|---|---|
| `both` | Значение по умолчанию. Объединяет БД и Typesense и показывает расхождения |
| `db` | Читает только PostgreSQL |
| `typesense` | Читает только Typesense |

Ответ `200`:

```json
{
  "synonyms": [
    {
      "collection": "products",
      "name": "sofa",
      "value": {
        "synonyms": ["диван", "софа"],
        "locale": "ru"
      },
      "in_db": true,
      "in_typesense": true,
      "values_match": true
    },
    {
      "collection": "products",
      "name": "old-sofa",
      "value": {
        "synonyms": ["диван", "канапе"]
      },
      "in_db": false,
      "in_typesense": true,
      "values_match": null
    }
  ]
}
```

Для экрана управления рекомендуется загружать `source=both` и визуально
показывать:

- `in_db && !in_typesense` — запись не дошла до Typesense;
- `!in_db && in_typesense` — запись есть только в Typesense;
- `values_match === false` — значения расходятся.

Список не пагинируется.

## Получить одну запись

```http
GET /api/admin/typesense/synonyms/{collection}/{name}
```

Этот эндпоинт читает запись только из PostgreSQL.

Ответ `200`:

```json
{
  "collection": "products",
  "name": "sofa",
  "value": {
    "synonyms": ["диван", "софа"],
    "locale": "ru"
  },
  "in_db": true,
  "in_typesense": null,
  "values_match": null
}
```

Если записи нет в БД:

```http
404 Not Found
```

```json
{
  "detail": "Синоним 'sofa' в коллекции 'products' не найден"
}
```

## Создать или обновить

```http
PUT /api/admin/typesense/synonyms/{collection}/{name}
Content-Type: application/json
```

`{name}` — стабильный технический идентификатор записи. Frontend должен
передавать его через `encodeURIComponent`.

Тело:

```json
{
  "value": {
    "synonyms": ["диван", "софа"],
    "locale": "ru"
  }
}
```

Операция является upsert: один URL используется и для создания, и для
обновления. Backend сначала сохраняет запись в БД, затем обновляет Typesense и
проверяет связь synonym set с коллекцией.

Ответ `200` — `SynonymRow`:

```json
{
  "collection": "products",
  "name": "sofa",
  "value": {
    "synonyms": ["диван", "софа"],
    "locale": "ru"
  },
  "in_db": true,
  "in_typesense": null,
  "values_match": null
}
```

Важные ошибки:

| Код | Когда возникает | Действие frontend |
|---|---|---|
| `422` | Ошибка схемы, пустые или повторяющиеся строки, один элемент без `root` | Показать ошибки формы |
| `502` | Запись сохранена в БД, но обновление Typesense не завершилось | Сообщить о частичном успехе и предложить повторить или синхронизировать |

После `502` не нужно повторно создавать локальную сущность: она уже находится
в БД.

## Удалить

```http
DELETE /api/admin/typesense/synonyms/{collection}/{name}
```

Backend удаляет запись из БД и пытается удалить соответствующий item из
Typesense. Операция идемпотентна.

Ответ `200`:

```json
{
  "deleted": "sofa",
  "collection": "products"
}
```

После удаления frontend должен удалить строку из локального состояния либо
повторно загрузить список с `source=both`.

## Синхронизация и источник истины

```http
POST /api/admin/typesense/synonyms/{collection}/sync
Content-Type: application/json
```

Тело:

```json
{
  "source": "db",
  "delete_missing": false
}
```

`source` обязателен:

| Значение | Направление |
|---|---|
| `db` | PostgreSQL → Typesense |
| `typesense` | Typesense → PostgreSQL |

Алгоритм:

1. Совпадающие записи получают `action: "skipped"`.
2. Отсутствующие или отличающиеся записи перезаписываются из выбранного
   источника и получают `action: "upserted"`.
3. Записи, существующие только на целевой стороне:
   - сохраняются при `delete_missing=false`;
   - удаляются при `delete_missing=true`.
4. Backend восстанавливает связь synonym set с коллекцией.

`delete_missing=true` — потенциально разрушительная операция. Frontend должен
показывать подтверждение с явно указанным направлением:

- «Заменить Typesense данными из БД и удалить лишнее»;
- «Заменить БД данными из Typesense и удалить лишнее».

Ответ `200`:

```json
{
  "collection": "products",
  "source": "db",
  "results": [
    {
      "name": "sofa",
      "action": "upserted",
      "error": null
    },
    {
      "name": "chairs",
      "action": "skipped",
      "error": null
    },
    {
      "name": "old-item",
      "action": "deleted",
      "error": null
    }
  ],
  "total_upserted": 1,
  "total_deleted": 1,
  "total_errors": 0
}
```

Типы:

```ts
export type SynonymSource = "db" | "typesense";
export type SynonymSyncAction =
  | "upserted"
  | "deleted"
  | "skipped"
  | "error";

export interface SynonymSyncRequest {
  source: SynonymSource;
  delete_missing?: boolean;
}

export interface SynonymSyncResult {
  name: string;
  action: SynonymSyncAction;
  error: string | null;
}

export interface SynonymSyncResponse {
  collection: string;
  source: SynonymSource;
  results: SynonymSyncResult[];
  total_upserted: number;
  total_deleted: number;
  total_errors: number;
}
```

HTTP `200` не означает, что каждый элемент обработан успешно. Frontend
обязательно должен проверять `total_errors` и строки с `action === "error"`.
Служебная ошибка связи набора с коллекцией может иметь
`name: "__collection_link__"`.

После синхронизации рекомендуется снова выполнить `GET ?source=both`, чтобы
обновить таблицу и убедиться, что расхождения устранены.

## Формат ошибок

Обычная ошибка:

```json
{
  "detail": "Описание ошибки"
}
```

Ошибка валидации FastAPI:

```json
{
  "detail": [
    {
      "type": "value_error",
      "loc": ["body", "value", "synonyms"],
      "msg": "Value error, Синонимы не должны повторяться",
      "input": ["диван", "диван"]
    }
  ]
}
```

Frontend не должен полагаться только на текст `msg`. Для привязки ошибки к
полю используйте `loc`, начиная после элемента `body`.

| Код | Значение |
|---|---|
| `200` | Операция принята; для sync дополнительно проверить `total_errors` |
| `401` | Нет действующей сессии |
| `403` | Недостаточно прав |
| `404` | Запись отсутствует в БД |
| `422` | Ошибка path/query/body-параметров |
| `502` | БД обновлена, но push в Typesense завершился ошибкой |
| `5xx` | Временная серверная ошибка; показать retry |

## Готовый TypeScript-клиент

```ts
export type SynonymSource = "both" | "db" | "typesense";

export interface SynonymValue {
  synonyms: string[];
  root?: string | null;
  locale?: string | null;
  symbols_to_index?: string[] | null;
}

export interface SynonymRow {
  collection: string;
  name: string;
  value: SynonymValue;
  in_db: boolean;
  in_typesense: boolean | null;
  values_match: boolean | null;
}

export interface SynonymListResponse {
  synonyms: SynonymRow[];
}

export interface SynonymSyncResponse {
  collection: string;
  source: "db" | "typesense";
  results: Array<{
    name: string;
    action: "upserted" | "deleted" | "skipped" | "error";
    error: string | null;
  }>;
  total_upserted: number;
  total_deleted: number;
  total_errors: number;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly payload: unknown,
  ) {
    super(`API request failed with status ${status}`);
  }
}

const API_URL = import.meta.env.VITE_API_URL ?? "";
const SYNONYMS_PATH = "/api/admin/typesense/synonyms";

async function apiRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    credentials: "include",
    headers: {
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...init.headers,
    },
  });

  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new ApiError(response.status, payload);
  }

  return response.json() as Promise<T>;
}

const segment = (value: string) => encodeURIComponent(value);

export const synonymsApi = {
  list(
    collection: string,
    source: SynonymSource = "both",
  ): Promise<SynonymListResponse> {
    return apiRequest(
      `${SYNONYMS_PATH}/${segment(collection)}?source=${source}`,
    );
  },

  get(collection: string, name: string): Promise<SynonymRow> {
    return apiRequest(
      `${SYNONYMS_PATH}/${segment(collection)}/${segment(name)}`,
    );
  },

  upsert(
    collection: string,
    name: string,
    value: SynonymValue,
  ): Promise<SynonymRow> {
    return apiRequest(
      `${SYNONYMS_PATH}/${segment(collection)}/${segment(name)}`,
      {
        method: "PUT",
        body: JSON.stringify({ value }),
      },
    );
  },

  remove(
    collection: string,
    name: string,
  ): Promise<{ deleted: string; collection: string }> {
    return apiRequest(
      `${SYNONYMS_PATH}/${segment(collection)}/${segment(name)}`,
      { method: "DELETE" },
    );
  },

  sync(
    collection: string,
    source: "db" | "typesense",
    deleteMissing = false,
  ): Promise<SynonymSyncResponse> {
    return apiRequest(
      `${SYNONYMS_PATH}/${segment(collection)}/sync`,
      {
        method: "POST",
        body: JSON.stringify({
          source,
          delete_missing: deleteMissing,
        }),
      },
    );
  },
};
```

Если API расположен на том же origin, `VITE_API_URL` можно оставить пустым.
Если используется отдельный API-host, переменная должна содержать origin без
завершающего `/`, например `https://api.example.ru`.

## Рекомендуемый сценарий UI

1. Пользователь выбирает коллекцию.
2. Frontend вызывает `list(collection, "both")`.
3. Таблица показывает имя, тип (`root` задан или нет), значения и состояние
   синхронизации.
4. Создание и редактирование выполняются через `upsert`.
5. После мутации frontend обновляет список.
6. Кнопка синхронизации требует выбрать источник истины.
7. При `delete_missing=true` показывается отдельное подтверждение.
8. После sync frontend показывает итоговые счётчики, раскрывает поэлементные
   ошибки и повторно загружает `source=both`.

## Чек-лист подключения

- [ ] API migration `146_typesense_synonyms.sql` применена на окружении.
- [ ] Frontend origin добавлен в CORS-конфигурацию backend.
- [ ] Все browser-запросы используют `credentials: "include"`.
- [ ] Service token отсутствует в frontend-коде и переменных сборки.
- [ ] Path-параметры проходят через `encodeURIComponent`.
- [ ] Форма различает двунаправленные и односторонние синонимы.
- [ ] Ошибка `502` отображается как частичный успех: БД уже обновлена.
- [ ] Sync UI проверяет `total_errors`, даже если HTTP-статус равен `200`.
- [ ] Для `delete_missing=true` предусмотрено подтверждение.
