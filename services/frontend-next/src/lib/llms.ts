import { APP_FEATURE_GROUPS, APP_LIMITS } from "@/content/app-features";
import { featurePagePath } from "@/content/feature-pages";
import { CALCULATOR_PAGES } from "@/content/calculators";
import { HOME_FAQ } from "@/content/home-faq";

import { examplePath } from "./calculator-agent";
import { CALCULATOR_PARAMS } from "./calculators";
import { SITE_ORIGIN } from "./env";

/**
 * Тексты `llms.txt` и `llms-full.txt` — описание сервиса для языковых моделей.
 *
 * Оба собираются из `content/app-features.ts` и `content/home-faq.ts`, то есть
 * из тех же строк, что видит посетитель главной. Отдельная копия для моделей
 * однажды уже отстала: в ней было пять функций, когда в приложении их было
 * двенадцать, и ассистентам неоткуда было узнать о калькуляторах и плане ремонта.
 *
 * `llms.txt` — короткий: по строке на функцию и ссылки. `llms-full.txt` —
 * подробности каждой функции, ограничения и FAQ одним файлом, чтобы агенту не
 * нужно было обходить страницы.
 *
 * Ссылки только на страницы, которые существуют: адрес, отвечающий 404, агент
 * запоминает как признак заброшенного сайта.
 */

const LEAD = `Бесплатное мобильное приложение (iPhone и Android) и веб-платформа для ремонта
и обустройства дома: каталог товаров магазинов вашего города, ИИ-дизайн интерьера
по фото, 12 калькуляторов материалов, пошаговый план ремонта со сметой и
журналом, поиск товара по фото и обычными словами, дизайнеры и мастера с
портфолио.`;

const AUDIENCE = `Для кого: владельцы квартир и домов, которые планируют или делают ремонт;
магазины и поставщики товаров для дома; дизайнеры и архитекторы; мастера ремонта
(сантехники, электрики, плиточники).`;

const OWNER = `## Владелец сервиса
Индивидуальный предприниматель Скорикова Светлана Сергеевна,
ИНН 616843421207, ОГРНИП 321619600130782.
Контакты: erablaga@mail.ru, +7 928 226-94-08, +7 918 555-32-98
(оба номера: Max, WhatsApp, Telegram)`;

function quote(text: string): string {
  return text
    .split("\n")
    .map((line) => `> ${line}`)
    .join("\n");
}

function pages(): string {
  return `## Страницы
- [Главная](${SITE_ORIGIN}/): все возможности приложения, частые вопросы
- [Возможности](${SITE_ORIGIN}/features): все функции по группам, у главных своя страница с шагами, ограничениями и вопросами
- [Калькуляторы ремонта](${SITE_ORIGIN}/calculators): обои, плитка, ламинат и паркет, краска; считают онлайн и по ссылке
- [Для бизнеса](${SITE_ORIGIN}/for-business): размещение каталога компании, портфолио экспертов и мастеров, кабинет на сайте
- [Скачать приложение](${SITE_ORIGIN}/download): App Store и Google Play
- [О проекте](${SITE_ORIGIN}/about): описание сервиса, контакты и реквизиты владельца
- [Контакты](${SITE_ORIGIN}/contact): телефоны, мессенджеры, почта
- [Подробное описание для ИИ-ассистентов](${SITE_ORIGIN}/llms-full.txt): все функции, ограничения и частые вопросы одним файлом
- [Карта сайта](${SITE_ORIGIN}/sitemap.xml): статьи журнала (/articles/...) и карточки товаров (/catalog/...)
- [Политика конфиденциальности](${SITE_ORIGIN}/privacy)
- [Пользовательское соглашение](${SITE_ORIGIN}/terms)`;
}

/**
 * Калькуляторы, которыми агент пользуется сам: GET по ссылке, без ключа.
 * Короткая версия — по ссылке-примеру на калькулятор, полная — с параметрами.
 * Всё из `content/calculators.ts` и `lib/calculators.ts`: пример в тексте
 * сверяется с расчётом в `tests/calculators.test.mjs`.
 */
function calculatorTools(full: boolean): string {
  const lines = [
    "## Калькуляторы, которыми можно пользоваться по ссылке",
    "Без ключа, регистрации и JavaScript. Проще всего — параметры прямо в пути страницы: /calculators/<вид>/<длина>/<ширина>/<высота>/<имя>-<значение>, например /calculators/tile/4/3/pack_area-1.44; сервер считает сам, и ответ словами стоит в начале страницы, дальше разбивка «Как посчитано». Те же параметры работают и после «?», а по адресу /calculators/api/<вид> дают JSON. Размеры в метрах (единицы при числе тоже понимаются: 270см, 2.5l, 7%), десятичная точка или запятая. Если значение не прочиталось, расчёта нет, а errors называет параметр; что взято по умолчанию, перечислено в assumptions.",
    `Описание OpenAPI: ${SITE_ORIGIN}/calculators/openapi.json`,
  ];
  for (const page of CALCULATOR_PAGES) {
    const api = page.agentExample.replace(`/calculators/${page.kind}`, `/calculators/api/${page.kind}`);
    lines.push(
      `- ${page.title}: ${SITE_ORIGIN}${examplePath(page.kind)} (${page.agentExampleNote}); JSON: ${SITE_ORIGIN}${api}`,
    );
    if (full) {
      for (const param of CALCULATOR_PARAMS[page.kind]) {
        const variants = param.enum ? ` [${param.enum.join(" | ")}]` : "";
        const aliases = param.aliases?.length ? ` (синонимы: ${param.aliases.join(", ")})` : "";
        lines.push(`  - ${param.name}: ${param.description}${variants}${aliases}`);
      }
    }
  }
  return lines.join("\n");
}

function limits(): string {
  return ["## Ограничения и цены", ...APP_LIMITS.map((line) => `- ${line}`)].join("\n");
}

export function llmsText(): string {
  const groups = APP_FEATURE_GROUPS.map((group) =>
    [
      `## ${group.title}`,
      ...group.features.map((feature) => {
        const path = featurePagePath(feature.id);
        const more = path ? ` [Подробнее](${SITE_ORIGIN}${path})` : "";
        return `- ${feature.title}. ${feature.card}${more}`;
      }),
    ].join("\n"),
  );

  return [
    "# Благоустрой",
    quote(LEAD),
    AUDIENCE,
    ...groups,
    calculatorTools(false),
    limits(),
    pages(),
    OWNER,
  ].join("\n\n") + "\n";
}

export function llmsFullText(): string {
  const groups = APP_FEATURE_GROUPS.map((group) =>
    [
      `## ${group.title}`,
      ...group.features.map((feature) =>
        [
          `### ${feature.title}`,
          feature.card,
          ...(featurePagePath(feature.id)
            ? [`Страница: ${SITE_ORIGIN}${featurePagePath(feature.id)}`]
            : []),
          "",
          ...feature.details.map((line) => `- ${line}`),
        ].join("\n"),
      ),
    ].join("\n\n"),
  );

  const faq = [
    "## Частые вопросы",
    ...HOME_FAQ.map((item) => `### ${item.q}\n${item.a}`),
  ].join("\n\n");

  return [
    "# Благоустрой: полное описание",
    quote(LEAD),
    AUDIENCE,
    `Краткая версия: ${SITE_ORIGIN}/llms.txt`,
    ...groups,
    calculatorTools(true),
    limits(),
    faq,
    pages(),
    OWNER,
  ].join("\n\n") + "\n";
}
