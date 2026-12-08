import { CALCULATOR_PAGES, calculatorPage } from "@/content/calculators";

import {
  CALCULATOR_KINDS,
  CALCULATOR_PARAMS,
  blockerMessage,
  calculatorPath,
  describeInput,
  evaluate,
  parseCalculatorQuery,
  type CalculatorKind,
  type ParamSpec,
  type ParsedQuery,
} from "./calculators";
import { calculatorUtm, tagLink } from "./calculator-links";
import { SITE_ORIGIN } from "./env";

/**
 * Калькуляторы для ИИ-агентов: JSON-ответ и описание OpenAPI.
 *
 * Агенту не нужно заполнять форму. Три равноправных входа, все считают одной
 * функцией (`lib/calculators.ts`):
 *   • страница `/calculators/<вид>?…` или `/calculators/<вид>/4/3/…` (параметры
 *     путём, для читалок без `?`) — ответ и «Как посчитано» в HTML без JS;
 *   • `/calculators/api/<вид>?…` — то же в JSON;
 *   • `/calculators/openapi.json` — описание параметров для агентов, которые
 *     подключают инструменты по OpenAPI.
 * `/api/` на домене занят api-server (nginx), поэтому JSON живёт под
 * `/calculators/api/`.
 */

export const CALCULATORS_PATH = "/calculators";
export const OPENAPI_PATH = "/calculators/openapi.json";

export const apiPath = (kind: CalculatorKind) => `/calculators/api/${kind}`;
export const pagePath = (kind: CalculatorKind) => `/calculators/${kind}`;

/** Установка приложения с меткой калькулятора: `/get` сам выберет магазин. */
export function appInstallUrl(kind: CalculatorKind | "hub"): string {
  return `/get?${new URLSearchParams(calculatorUtm(kind, "site"))}`;
}

/** Ссылка для человека из ответа агенту: с меткой агентского трафика. */
const agentLink = (url: string, kind: CalculatorKind) => tagLink(url, kind, "agent");

type Query = Record<string, string | string[] | undefined>;

/** Параметры этого калькулятора под основными именами: для формы и ссылок. */
export function knownParams(kind: CalculatorKind, query: Query): Record<string, string> {
  return parseCalculatorQuery(kind, query).params;
}

/**
 * Пример-ссылка калькулятора с параметрами в пути: `agentExample` из
 * `content/calculators.ts`, переписанный путём (`/calculators/floor/5/4/…`).
 */
export function examplePath(kind: CalculatorKind): string {
  const example = new URL(calculatorPage(kind)!.agentExample, SITE_ORIGIN);
  return calculatorPath(kind, parseCalculatorQuery(kind, Object.fromEntries(example.searchParams)).params);
}

/**
 * JSON-ответ API. Поля в snake_case, единицы в именах: агенту не гадать.
 *
 * Агент получает не только число, но и то, на чём оно стоит: `input_summary`
 * (с какими данными посчитано), `assumptions` (что взято по умолчанию),
 * `ignored_params` (что из запроса не понято). Нечитаемое значение — не
 * подставляем своё, а отвечаем `ok: false` с `errors`.
 */
export function calculatorPayload(parsed: ParsedQuery) {
  const kind = parsed.kind;
  const outcome = evaluate(parsed);
  const page = calculatorPage(kind)!;
  const params = parsed.params;
  const base = {
    calculator: kind,
    title: page.title,
    input: params,
    // При ошибке пересказ соврал бы: вместо непрочитанной высоты в нём стояла
    // бы высота по умолчанию.
    ...(parsed.touched && Object.keys(parsed.errors).length === 0
      ? { input_summary: describeInput(parsed) }
      : {}),
    ...(parsed.ignored.length > 0
      ? {
          ignored_params: parsed.ignored,
          ignored_hint: `Эти параметры калькулятор не знает. Список: ${SITE_ORIGIN}${apiPath(kind)} без параметров или ${SITE_ORIGIN}${OPENAPI_PATH}.`,
        }
      : {}),
    // Путём, а не через `?`: ссылку открывают и читалки, отбрасывающие запрос.
    page_url: agentLink(`${SITE_ORIGIN}${calculatorPath(kind, params)}`, kind),
    method_url: agentLink(`${SITE_ORIGIN}${pagePath(kind)}#method`, kind),
    app_url: agentLink(`${SITE_ORIGIN}${appInstallUrl(kind)}`, kind),
    source:
      "Расчёт повторяет калькуляторы приложения «Благоустрой» (erablaga.ru): те же формулы и та же разбивка «Как посчитано».",
  };
  const errors = Object.keys(parsed.errors).length > 0 ? parsed.errors : undefined;

  if (!outcome.ok) {
    return {
      ...base,
      ok: false as const,
      blocker: outcome.blocker,
      message: blockerMessage(outcome),
      errors,
      parameters: CALCULATOR_PARAMS[kind].map(({ label: _label, ...spec }) => spec),
      example_url: `${SITE_ORIGIN}${page.agentExample.replace(pagePath(kind), apiPath(kind))}`,
    };
  }
  return {
    ...base,
    ok: true as const,
    mode: outcome.mode,
    summary: outcome.summary,
    quantity: outcome.quantity,
    unit: outcome.unit,
    surface: outcome.surface,
    surface_area_m2: round(outcome.surfaceAreaM2),
    details: outcome.details,
    assumptions: parsed.assumptions.map((item) => item.text),
    breakdown: outcome.breakdown.map((line) => ({
      label: line.label,
      value: line.value,
      ...(line.total ? { total: true } : {}),
    })),
    notes: outcome.notes,
    ...(outcome.mode === "area"
      ? {
          hint:
            kind === "wallpaper"
              ? "Добавьте roll (ширина x длина рулона), чтобы получить число рулонов."
              : kind === "paint"
                ? "Добавьте coverage и can, чтобы получить число банок."
                : "Добавьте pack_area, чтобы получить число упаковок.",
        }
      : {}),
  };
}

const round = (value: number) => Math.round(value * 100) / 100;

/** Список калькуляторов: индекс API. */
export function calculatorsIndex() {
  return {
    name: "Калькуляторы материалов «Благоустрой»",
    description:
      "Сколько нужно обоев, плитки, ламината или краски на комнату. Бесплатно, без ключа и регистрации; GET-запрос с параметрами, ответ в JSON с разбивкой расчёта.",
    openapi: `${SITE_ORIGIN}${OPENAPI_PATH}`,
    calculators: CALCULATOR_PAGES.map((page) => ({
      calculator: page.kind,
      title: page.title,
      api_url: `${SITE_ORIGIN}${apiPath(page.kind)}`,
      page_url: agentLink(`${SITE_ORIGIN}${pagePath(page.kind)}`, page.kind),
      example_url: `${SITE_ORIGIN}${page.agentExample.replace(pagePath(page.kind), apiPath(page.kind))}`,
      parameters: CALCULATOR_PARAMS[page.kind].map(({ label: _label, ...spec }) => spec),
    })),
  };
}

function openapiParam(spec: ParamSpec) {
  return {
    name: spec.name,
    in: "query",
    required: false,
    description: spec.aliases?.length
      ? `${spec.description}. Синонимы имени: ${spec.aliases.join(", ")}`
      : spec.description,
    schema: {
      type: spec.type,
      ...(spec.enum ? { enum: spec.enum } : {}),
    },
    ...(spec.example ? { example: spec.example } : {}),
  };
}

export function calculatorsOpenApi() {
  const lineSchema = {
    type: "object",
    properties: {
      label: { type: "string" },
      value: { type: "string" },
      total: { type: "boolean" },
    },
    required: ["label", "value"],
  };
  const paths: Record<string, unknown> = {};
  for (const kind of CALCULATOR_KINDS) {
    const page = calculatorPage(kind)!;
    paths[apiPath(kind)] = {
      get: {
        operationId: `calculate_${kind}`,
        summary: page.title,
        description: `${page.lead}\n\nПример: ${SITE_ORIGIN}${page.agentExample.replace(pagePath(kind), apiPath(kind))} — ${page.agentExampleNote}.`,
        parameters: CALCULATOR_PARAMS[kind].map(openapiParam),
        responses: {
          "200": {
            description:
              "Расчёт или причина, по которой посчитать нельзя (ok: false, message говорит, каких параметров не хватает).",
            content: {
              "application/json": {
                schema: {
                  type: "object",
                  properties: {
                    ok: { type: "boolean" },
                    calculator: { type: "string", enum: [...CALCULATOR_KINDS] },
                    title: { type: "string" },
                    input: {
                      type: "object",
                      additionalProperties: { type: "string" },
                      description: "Понятые параметры запроса под основными именами",
                    },
                    summary: { type: "string", description: "Ответ одной строкой: «7 рулонов»" },
                    quantity: {
                      type: ["integer", "null"],
                      description: "Сколько купить; null, если известна только площадь",
                    },
                    unit: { type: ["string", "null"] },
                    mode: {
                      type: "string",
                      enum: ["exact", "area"],
                      description: "exact — рулоны, упаковки, банки; area — только площадь",
                    },
                    breakdown: { type: "array", items: lineSchema, description: "Как посчитано" },
                    notes: { type: "array", items: { type: "string" } },
                    details: {
                      type: "object",
                      additionalProperties: { type: "number" },
                      description: "Числа расчёта: strips, rolls, packs, litres, cans, площади в м²",
                    },
                    input_summary: { type: "string", description: "С какими данными посчитано" },
                    assumptions: {
                      type: "array",
                      items: { type: "string" },
                      description: "Что не задано и взято по умолчанию (высота 2,7 м, два слоя)",
                    },
                    ignored_params: {
                      type: "array",
                      items: { type: "string" },
                      description: "Параметры запроса, которых калькулятор не знает",
                    },
                    errors: {
                      type: "object",
                      additionalProperties: { type: "string" },
                      description: "Параметр → почему не прочитался; при ошибках расчёта нет",
                    },
                    surface: {
                      type: "string",
                      enum: ["floor", "walls", "ceiling"],
                      description: "Какая поверхность посчитана",
                    },
                    surface_area_m2: { type: "number", description: "Площадь поверхности до запаса, м²" },
                    hint: {
                      type: "string",
                      description: "При mode: area — какого параметра не хватает до точного числа",
                    },
                    ignored_hint: { type: "string", description: "Где взять список параметров" },
                    message: { type: "string", description: "Что сделать, если ok: false" },
                    blocker: {
                      type: "string",
                      enum: ["missingRoom", "missingPerimeter", "missingInputs", "invalidInput"],
                      description: "Почему расчёта нет (при ok: false)",
                    },
                    parameters: {
                      type: "array",
                      items: { type: "object" },
                      description: "Параметры калькулятора (при ok: false)",
                    },
                    example_url: { type: "string", description: "Рабочий пример запроса (при ok: false)" },
                    page_url: {
                      type: "string",
                      description:
                        "Тот же расчёт на странице для человека: дайте его пользователю, чтобы проверить и поменять параметры",
                    },
                    method_url: { type: "string", description: "Как устроен расчёт: формулы и допущения" },
                    app_url: {
                      type: "string",
                      description: "Установка приложения «Благоустрой» с этим калькулятором",
                    },
                    source: { type: "string", description: "Источник расчёта для ссылки в ответе" },
                  },
                  required: ["ok", "calculator", "title", "input", "page_url", "source"],
                },
              },
            },
          },
          "400": { description: "Параметр не удалось прочитать; errors называет какой и почему." },
        },
      },
    };
  }
  return {
    openapi: "3.1.0",
    info: {
      title: "Калькуляторы материалов «Благоустрой»",
      version: "1.0.0",
      description:
        "Расчёт обоев (по полосам с раппортом), плитки и напольных покрытий (запас по способу укладки) и краски (расход по меньшему краю). Формулы те же, что в мобильном приложении «Благоустрой». Без ключа, только GET.",
    },
    servers: [{ url: SITE_ORIGIN }],
    paths,
  };
}

export const JSON_HEADERS = {
  "Content-Type": "application/json; charset=utf-8",
  // Расчёт — чистая функция параметров: кэшировать можно сколько угодно.
  "Cache-Control": "public, max-age=86400",
  // Агенты в браузере (и веб-инструменты ассистентов) ходят с чужого origin.
  "Access-Control-Allow-Origin": "*",
};
