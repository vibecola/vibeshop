/**
 * Метки ссылок калькуляторов: откуда пришёл человек.
 *
 * Ссылки в JSON-ответе API (`page_url`, `method_url`, `app_url`) читает не
 * человек, а ИИ-агент, и показывает их пользователю в своём ответе. Переход по
 * такой ссылке — трафик от ассистента, и без своей метки он неотличим от
 * обычного захода на сайт: `app_url` раньше нёс `utm_source=site`, как кнопка
 * на странице. Метка стоит только на ссылках для человека; адреса самого API
 * (`api_url`, `example_url`) агент вызывает сам, и метка там не нужна.
 *
 * `utm_*` калькулятор не считает своими параметрами (`SERVICE_PARAM` в
 * `calculators.ts`), так что на странице они не попадут в «не понятые».
 *
 * Модуль без импортов: его проверяет `tests/calculators.test.mjs`.
 */

export type LinkSource = "site" | "agent";

const SOURCES: Record<LinkSource, { utm_source: string; utm_medium: string }> = {
  site: { utm_source: "site", utm_medium: "web" },
  agent: { utm_source: "ai_agent", utm_medium: "api" },
};

/** Метки калькулятора `kind` (или хаба) для перехода из `source`. */
export function calculatorUtm(kind: string, source: LinkSource): Record<string, string> {
  return { ...SOURCES[source], utm_campaign: "web_calculator", utm_content: kind };
}

/**
 * Ставит метки на абсолютную ссылку, не трогая остальные параметры и `#якорь`.
 * Метки, которые уже были (`app_url` строится из ссылки для сайта),
 * заменяются.
 */
export function tagLink(url: string, kind: string, source: LinkSource): string {
  const parsed = new URL(url);
  for (const [name, value] of Object.entries(calculatorUtm(kind, source))) {
    parsed.searchParams.set(name, value);
  }
  return parsed.toString();
}
