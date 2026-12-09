/**
 * Поддельный api-server для e2e.
 *
 * Единственное место с фикстурами: по нему ходит и серверный гейт Next
 * (`INTERNAL_API_BASE_URL`, оттуда `requireCompanyUser`), и браузер — его
 * `/api/**` Playwright перенаправляет сюда же. Две подмены вместо одной
 * означали бы две правды об одной компании, то есть ровно ту вторую копию, от
 * которой в этом сервисе отказываются везде.
 *
 * Сам файл — только сервер: разбор запроса, счётчик обращений и порядок
 * маршрутов. Что именно отвечать, знают модули в `routes/`, а чем они при этом
 * располагают — `state.mjs`. Разложено так после того, как стало ясно, что
 * один раздел рос до 147 строк с состоянием в модульных переменных: на двадцати
 * спеках такой файл превращается в свалку флагов, которые никто не сбрасывает.
 */

import { createServer } from "node:http";

import * as activity from "./routes/activity.mjs";
import * as adminOrders from "./routes/admin-orders.mjs";
import * as analytics from "./routes/analytics.mjs";
import * as catalogImport from "./routes/catalog-import.mjs";
import * as directions from "./routes/directions.mjs";
import * as orders from "./routes/orders.mjs";
import * as procurement from "./routes/procurement.mjs";
import * as procurementDesigner from "./routes/procurement-designer.mjs";
import * as publicEntities from "./routes/public.mjs";
import * as session from "./routes/session.mjs";
import * as support from "./routes/support.mjs";
import * as tours from "./routes/tours.mjs";
import { applyScenario, createState } from "./state.mjs";

/**
 * Порядок важен: первый ответивший выигрывает.
 *
 * Сессия первой, потому что её адреса точные и коротких совпадений не дают, а
 * маршруты разделов ищут по хвосту пути (`endsWith("/feeds")`) — они обязаны
 * стоять после всего, что знает свой адрес целиком.
 */
const ROUTES = [
  directions, session, procurement, procurementDesigner, tours, activity, adminOrders,
  analytics, publicEntities, orders, catalogImport, support,
];

let state = createState();

/**
 * Заголовки CORS — заплатка на артефакт стенда, а не на что-то из прода.
 *
 * В проде и приложение, и api-server стоят за одним nginx, и `/api/**` для
 * браузера свой. В прогоне nginx нет: `page.route` уводит эти адреса на
 * заглушку, а она слушает СВОЙ порт, и для браузера это уже чужой origin.
 *
 * Chromium и Firefox запрос при таком перенаправлении пропускают, WebKit — нет:
 * он честно требует CORS и валит всё, что уходит с `credentials: "include"`.
 * Именно так три проверки и покраснели на нём, оставшись зелёными на двух
 * других движках — то есть кроссбраузерный прогон нашёл расхождение движков
 * ровно там, где обещал, только в стенде, а не в приложении.
 *
 * `*` здесь не годится: с куками браузер требует точный origin и явное
 * разрешение на них.
 */
function cors(req, res) {
  const origin = req.headers.origin;
  if (!origin) return;
  res.setHeader("access-control-allow-origin", origin);
  res.setHeader("access-control-allow-credentials", "true");
  // Список заголовков не перечисляем, а возвращаем запрошенный: их добавляет не
  // только наш код — Sentry подмешивает `sentry-trace` и `baggage`, — и
  // перечисление здесь было бы копией чужого списка, отстающей на одну правку.
  res.setHeader(
    "access-control-allow-headers",
    req.headers["access-control-request-headers"] ?? "content-type",
  );
  res.setHeader("access-control-allow-methods", "GET,POST,PATCH,PUT,DELETE,OPTIONS");
}

const json = (res) => (code, body) => {
  res.writeHead(code, { "content-type": "application/json" });
  res.end(JSON.stringify(body));
  return true;
};

/** Тело запроса целиком. Только для маршрутов, которым оно правда нужно. */
function bodyReader(req) {
  return () =>
    new Promise((resolve) => {
      let body = "";
      req.on("data", (chunk) => (body += chunk));
      req.on("end", () => resolve(body));
    });
}

async function handle(req, res, url) {
  const path = url.pathname;
  const method = req.method ?? "GET";
  const send = json(res);

  cors(req, res);
  // Предполётный запрос сам по себе ничего не значит: браузер спрашивает
  // разрешения, и ответить надо ДО того, как маршруты начнут искать путь —
  // иначе он получит 404 и отменит настоящий запрос.
  if (method === "OPTIONS") {
    res.writeHead(204);
    res.end();
    return true;
  }

  if (path === "/__scenario" && method === "POST") {
    state = applyScenario(
      createState(),
      url.searchParams.get("name") ?? "idle",
      url.searchParams.get("role"),
    );
    // Остальные поля — прямым списком в query: `?refresh=expired`. Иначе
    // каждый новый случай требовал бы своего имени сценария, и имён стало бы
    // больше, чем тестов.
    for (const [key, value] of url.searchParams) {
      if (key === "name" || key === "role") continue;
      if (!Object.hasOwn(state, key)) return send(400, { detail: `нет поля ${key}` });
      state[key] = value === "true" ? true : value === "false" ? false : coerce(value);
    }
    return send(200, { ok: true });
  }

  // Сколько раз спросили каждый адрес. Проверка «пять вкладок обновили куку
  // один раз» иначе невыразима: на экране это никак не видно.
  if (path === "/__calls" && method === "GET") {
    return send(200, Object.fromEntries(state.calls));
  }

  // Чем закончились показы подсказок: сайт пишет это на сервер, а не рисует.
  if (path === "/__tours" && method === "GET") {
    return send(200, state.toursMarked);
  }

  // Проба связи кабинета (`REACHABILITY_PROBE_URL`). Отвечает как настоящий
  // api-server: ничего не считает, никуда не ходит. В счётчик не попадает
  // намеренно — ходит она по таймеру, и её число зависит от того, сколько тест
  // простоял без связи, а не от того, что он проверяет.
  if (path === "/api/health" && method === "GET") {
    return send(200, { status: "ok" });
  }

  const key = `${method} ${path}`;
  state.calls.set(key, (state.calls.get(key) ?? 0) + 1);

  for (const route of ROUTES) {
    const answered = await route.handle({
      path,
      method,
      url,
      state,
      json: send,
      readBody: bodyReader(req),
    });
    if (answered) return true;
  }

  return send(404, { detail: `Нет фикстуры для ${path}` });
}

/** `"503"` → `503`, `"expired"` → `"expired"`. Числа в состоянии — числа. */
function coerce(value) {
  const asNumber = Number(value);
  return value !== "" && Number.isFinite(asNumber) ? asNumber : value;
}

export async function startFixtureServer(port) {
  const server = createServer((req, res) => {
    const url = new URL(req.url, `http://127.0.0.1:${port}`);
    handle(req, res, url).catch((error) => {
      res.writeHead(500, { "content-type": "application/json" });
      res.end(JSON.stringify({ detail: String(error) }));
    });
  });
  await new Promise((resolve) => server.listen(port, "127.0.0.1", resolve));
  return { close: () => new Promise((resolve) => server.close(resolve)) };
}

// Запуск отдельным процессом: его поднимает Playwright как webServer.
if (process.argv[1]?.endsWith("api-server.mjs")) {
  const port = Number(process.env.FIXTURE_PORT ?? 8477);
  await startFixtureServer(port);
  console.log(`fixture api-server on ${port}`);
}
