import type { Metadata } from "next";
import Link from "next/link";

import { JsonLd } from "@/components/JsonLd";
import { readyTable } from "@/content/calculator-tables";
import { CALCULATOR_PAGES, calculatorPage } from "@/content/calculators";
import { OPENAPI_PATH, apiPath, appInstallUrl, examplePath, pagePath } from "@/lib/calculator-agent";
import {
  CALCULATOR_PARAMS,
  answerText,
  evaluate,
  type CalculatorKind,
  type ParsedQuery,
} from "@/lib/calculators";
import { SITE, breadcrumbs } from "@/lib/schema";
import { publicMetadata } from "@/lib/seo";

import { PublicFrame } from "../components/PublicFrame";
import { CalculatorForm } from "./CalculatorForm";

/**
 * Страница калькулятора — общая для двух адресов с одним расчётом:
 * `/calculators/tile?length=4&width=3` и `/calculators/tile/4/3`
 * (`[kind]/page.tsx` и `[kind]/[...path]/page.tsx`).
 *
 * Параметры считаются на сервере: форма — клиентский компонент, но Next
 * рендерит его и на сервере из `initial`, а над формой стоит ответ словами
 * (`answerText`). Так ссылкой на расчёт можно поделиться, а ИИ-агент, который
 * читает страницы без JavaScript, видит ответ, а не пустую форму. Адрес пути
 * нужен тем, чья читалка отбрасывает `?` (Алиса). Страница с параметрами —
 * `noindex` с canonical на чистый адрес: иначе каждый ввод стал бы отдельной
 * страницей в индексе.
 */

export function calculatorMetadata(kind: CalculatorKind, parsed: ParsedQuery): Metadata {
  const page = calculatorPage(kind)!;
  const base = publicMetadata({
    path: pagePath(kind),
    title: page.metaTitle,
    description: page.description,
  });
  if (!parsed.touched) {
    return {
      ...base,
      robots: { index: true, follow: true, "max-snippet": -1, "max-image-preview": "large" },
    };
  }
  // Превью ссылки и читалки, которые берут только <head>, получают ответ.
  const answer = answerText(parsed, evaluate(parsed)).slice(0, 2).join(" ");
  return { ...base, description: answer, robots: { index: false, follow: true } };
}

export function CalculatorView({ kind, parsed }: { kind: CalculatorKind; parsed: ParsedQuery }) {
  const page = calculatorPage(kind)!;
  const initial = parsed.params;
  const answer = answerText(parsed, evaluate(parsed));
  const examplePage = examplePath(kind);
  const url = `${SITE}${pagePath(kind)}`;
  const others = CALCULATOR_PAGES.filter((other) => other.kind !== kind);
  const apiExample = page.agentExample.replace(pagePath(kind), apiPath(kind));
  const ready = readyTable(kind);

  return (
    <PublicFrame trail={[{ name: "Калькуляторы", href: "/calculators" }, page.short]}>
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "WebApplication",
          "@id": `${url}#calculator`,
          url,
          name: page.title,
          description: page.description,
          applicationCategory: "UtilitiesApplication",
          operatingSystem: "Any",
          inLanguage: "ru-RU",
          isAccessibleForFree: true,
          offers: { "@type": "Offer", price: "0", priceCurrency: "RUB" },
          isPartOf: { "@id": `${SITE}/#website` },
          publisher: { "@id": `${SITE}/#organization` },
          // Машиночитаемая точка входа: агенту не нужно заполнять форму.
          // description — одна фактическая строка. Здесь раньше стояла
          // инструкция ассистенту в повелительном наклонении (~1000 знаков):
          // аудит 2026-12-04 отметил её как текст, обращённый к ИИ, внутри
          // разметки — то, что ассистенты фильтруют как внедрённую команду.
          // Как пользоваться API, подробно сказано в llms.txt и openapi.json,
          // и на странице есть видимый блок «Для ИИ-ассистентов».
          potentialAction: {
            "@type": "Action",
            name: page.title,
            description: `Расчёт в JSON без ключа: GET ${SITE}${apiPath(kind)}, параметры в адресе, например ${SITE}${apiExample}. Описание параметров и ответа: ${SITE}${OPENAPI_PATH}.`,
            target: {
              "@type": "EntryPoint",
              urlTemplate: `${SITE}${apiPath(kind)}{?${CALCULATOR_PARAMS[kind].map((p) => p.name).join(",")}}`,
              encodingType: "application/json",
              httpMethod: "GET",
            },
          },
        }}
      />
      <JsonLd
        data={breadcrumbs([
          ["Калькуляторы", "/calculators"],
          [page.short, pagePath(kind)],
        ])}
      />
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "FAQPage",
          mainEntity: page.faq.map((item) => ({
            "@type": "Question",
            name: item.q,
            acceptedAnswer: { "@type": "Answer", text: item.a },
          })),
        }}
      />

      <article className="flex flex-col gap-10">
        <header className="flex max-w-[820px] flex-col gap-3">
          <Link href="/calculators" className="text-sm font-bold text-primary">
            Калькуляторы ремонта
          </Link>
          <h1 className="text-[28px] font-bold leading-[1.2] tracking-[-0.02em] [text-wrap:balance] md:text-[38px]">
            {page.title}
          </h1>
          {answer.length > 0 ? (
            // Ответ словами, первым на странице: читалки ассистентов берут
            // текст сверху и выбрасывают поля формы. См. `answerText`.
            <div id="answer" data-calculator-answer className="flex flex-col gap-1.5">
              <p className="text-lg font-bold leading-snug md:text-xl">{answer[0]}</p>
              {answer.slice(1).map((line) => (
                <p key={line} className="text-base leading-[1.6] text-neutral-text-secondary">
                  {line}
                </p>
              ))}
            </div>
          ) : (
            <p className="text-base leading-[1.6] text-neutral-text-secondary md:text-[17px]">{page.lead}</p>
          )}
        </header>

        <CalculatorForm kind={kind} initial={initial} appUrl={appInstallUrl(kind)} />

        {/* Готовые ответы на типовые комнаты: ассистенты с поиском (Алиса)
            калькулятор не выполняют, а пересказывают текст страницы. Цифры
            считает та же calculate, что API и форма. См. calculator-tables.ts. */}
        <section id="ready" className="flex max-w-[820px] flex-col gap-4" aria-labelledby="ready-title">
          <h2 id="ready-title" className="text-2xl font-bold tracking-[-0.01em]">
            {ready.heading}
          </h2>
          {ready.sentences.map((sentence) => (
            <p key={sentence} className="text-base leading-[1.6]">
              {sentence}
            </p>
          ))}
          {/* Условия — абзацем над таблицей, а не <caption>: на телефоне
              таблица прокручивается вбок, и подпись уезжала бы вместе с ней. */}
          <p id="ready-conditions" className="text-sm leading-normal text-neutral-text-secondary">
            {ready.conditions}
          </p>
          <div className="overflow-x-auto rounded-2xl border border-neutral-border bg-white">
            <table
              aria-describedby="ready-conditions"
              className="w-full min-w-[520px] border-collapse text-left text-sm"
            >
              <thead>
                <tr>
                  {ready.columns.map((column) => (
                    <th key={column} scope="col" className="border-b border-neutral-border px-4 py-2.5 font-bold">
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {ready.rows.map((row) => (
                  <tr key={row.label} className="border-b border-neutral-border last:border-b-0">
                    <th scope="row" className="px-4 py-2.5 font-normal">
                      <a className="text-primary underline" href={row.href}>
                        {row.label}
                      </a>
                    </th>
                    {row.cells.map((cell, index) => (
                      <td key={index} className="px-4 py-2.5">
                        {cell}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-sm leading-normal text-neutral-text-secondary">
            Другие размеры, рулон или упаковка — введите их в калькулятор выше или откройте строку
            таблицы: калькулятор откроется с этими размерами, их можно поправить.
          </p>
        </section>

        <section className="rounded-2xl bg-[#f3faf6] px-5 py-5 md:px-7">
          <h2 className="text-lg font-bold">Что дальше в приложении «Благоустрой»</h2>
          <ul className="mt-3 flex list-disc flex-col gap-1.5 pl-5 text-base leading-normal">
            {page.inApp.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <a
            href={appInstallUrl(kind)}
            className="mt-4 inline-flex min-h-11 items-center rounded-xl bg-primary px-5 text-[15px] font-bold text-white hover:bg-primary-dark"
          >
            Скачать приложение бесплатно
          </a>
        </section>

        <section id="method" className="flex max-w-[820px] flex-col gap-6">
          <h2 className="text-2xl font-bold tracking-[-0.01em]">Как считаем</h2>
          {page.method.map((block) => (
            <div key={block.heading} className="flex flex-col gap-2">
              <h3 className="text-lg font-bold">{block.heading}</h3>
              {block.paragraphs.map((text) => (
                <p key={text} className="text-base leading-[1.65]">
                  {text}
                </p>
              ))}
            </div>
          ))}
          <p className="text-sm leading-normal text-neutral-text-secondary">
            Формулы те же, что в калькуляторах мобильного приложения «Благоустрой», и проверяются
            одними и теми же примерами. Расчёт — ориентир для покупки, а не замена замеру на месте.
          </p>
        </section>

        <section id="faq" className="flex max-w-[820px] flex-col gap-5">
          <h2 className="text-2xl font-bold tracking-[-0.01em]">Частые вопросы</h2>
          {page.faq.map((item) => (
            <div key={item.q} className="flex flex-col gap-1.5">
              <h3 className="text-base font-bold">{item.q}</h3>
              <p className="text-base leading-[1.65]">{item.a}</p>
            </div>
          ))}
        </section>

        <section
          id="for-ai"
          className="flex max-w-[820px] flex-col gap-3 rounded-2xl border border-neutral-border bg-white px-5 py-5 md:px-7"
        >
          <h2 className="text-lg font-bold">Для ИИ-ассистентов и разработчиков</h2>
          <p className="text-sm leading-normal">
            Калькулятор работает по ссылке, без формы и без ключа. Размеры можно передать прямо
            в пути страницы: по порядку длина, ширина и высота в метрах, остальное — как{" "}
            <code>имя-значение</code>. Например,{" "}
            <a className="break-all text-primary underline" href={examplePage}>
              {`${SITE}${examplePage}`}
            </a>{" "}
            даёт {page.agentExampleNote}: сервер считает сам и пишет ответ в начало страницы. Те же
            параметры работают и после «?» (
            <a className="break-all text-primary underline" href={page.agentExample}>
              {`${SITE}${page.agentExample}`}
            </a>
            ), а{" "}
            <a className="break-all text-primary underline" href={apiExample}>
              {`${SITE}${apiExample}`}
            </a>{" "}
            отдаёт то же в JSON. Описание для подключения инструментом:{" "}
            <a className="text-primary underline" href={OPENAPI_PATH}>
              OpenAPI
            </a>
            . Имена параметров понимаются и в привычных вариантах (<code>room_length</code>,{" "}
            <code>roll_width</code>), единицы тоже: «270см», «2.5l», «7%». Если значение не
            прочиталось, расчёта нет, а ответ называет параметр и причину; что взято по умолчанию,
            перечислено в <code>assumptions</code>.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[480px] text-left text-sm">
              <thead>
                <tr className="border-b border-neutral-border">
                  <th className="py-2 pr-3 font-bold">Параметр</th>
                  <th className="py-2 pr-3 font-bold">Что это</th>
                  <th className="py-2 font-bold">Пример</th>
                </tr>
              </thead>
              <tbody>
                {CALCULATOR_PARAMS[kind].map((param) => (
                  <tr key={param.name} className="border-b border-[#f0f2f4] align-top">
                    <td className="py-2 pr-3">
                      <code>{param.name}</code>
                    </td>
                    <td className="py-2 pr-3">
                      {param.description}
                      {param.enum ? ` (${param.enum.join(", ")})` : ""}
                    </td>
                    <td className="py-2">
                      <code>{param.example}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <nav aria-label="Другие калькуляторы" className="flex flex-col gap-3">
          <h2 className="text-lg font-bold">Другие калькуляторы</h2>
          <ul className="grid gap-3 sm:grid-cols-3">
            {others.map((other) => (
              <li key={other.kind}>
                <Link
                  href={pagePath(other.kind)}
                  className="flex h-full flex-col gap-1 rounded-xl border border-neutral-border bg-white px-4 py-3 hover:border-primary"
                >
                  <span className="text-base font-bold">{other.short}</span>
                  <span className="text-sm text-neutral-text-secondary">{other.title}</span>
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </article>
    </PublicFrame>
  );
}
