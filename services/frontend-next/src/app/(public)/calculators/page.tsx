import type { Metadata } from "next";
import Link from "next/link";

import { JsonLd } from "@/components/JsonLd";
import { APP_ONLY_CALCULATORS, CALCULATOR_PAGES } from "@/content/calculators";
import { OPENAPI_PATH, appInstallUrl, pagePath } from "@/lib/calculator-agent";
import { SITE, breadcrumbs } from "@/lib/schema";
import { publicMetadata } from "@/lib/seo";

import { PublicFrame } from "../components/PublicFrame";

/**
 * `/calculators` — хаб веб-калькуляторов.
 *
 * Четыре калькулятора первой волны (этап 3 `site-features-plan.md`) и честный
 * список того, что пока есть только в приложении. Ссылки на страницы — обычные
 * `<a>` в серверном HTML: через них краулер доходит до калькуляторов.
 */
export const metadata: Metadata = {
  ...publicMetadata({
    path: "/calculators",
    title: "Калькуляторы ремонта онлайн: обои, плитка, ламинат, краска | Благоустрой",
    description:
      "Бесплатные калькуляторы материалов: сколько рулонов обоев, упаковок плитки и ламината, банок краски нужно на комнату. С разбивкой «Как посчитано».",
  }),
  robots: { index: true, follow: true, "max-snippet": -1 },
};

export default function CalculatorsHubPage() {
  return (
    <PublicFrame trail={["Калькуляторы"]}>
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "CollectionPage",
          "@id": `${SITE}/calculators#page`,
          url: `${SITE}/calculators`,
          name: "Калькуляторы ремонта онлайн",
          inLanguage: "ru-RU",
          isPartOf: { "@id": `${SITE}/#website` },
          about: { "@id": `${SITE}/#app` },
          mainEntity: {
            "@type": "ItemList",
            itemListElement: CALCULATOR_PAGES.map((page, index) => ({
              "@type": "ListItem",
              position: index + 1,
              name: page.title,
              url: `${SITE}${pagePath(page.kind)}`,
            })),
          },
        }}
      />
      <JsonLd data={breadcrumbs([["Калькуляторы", "/calculators"]])} />

      <div className="flex flex-col gap-10">
        <header className="flex max-w-[820px] flex-col gap-3">
          <h1 className="text-[28px] font-bold leading-[1.2] tracking-[-0.02em] md:text-[38px]">
            Калькуляторы ремонта
          </h1>
          <p className="text-base leading-[1.6] text-neutral-text-secondary md:text-[17px]">
            Посчитайте, сколько обоев, плитки, ламината или краски нужно на комнату. Обои считаются
            по полосам с учётом раппорта, плитка и пол с запасом под способ укладки, краска по
            меньшему краю расхода. Под каждым ответом есть «Как посчитано»: расчёт можно проверить.
            Формулы те же, что в приложении «Благоустрой».
          </p>
        </header>

        <ul className="grid gap-4 sm:grid-cols-2">
          {CALCULATOR_PAGES.map((page) => (
            <li key={page.kind}>
              <Link
                href={pagePath(page.kind)}
                className="flex h-full flex-col gap-2 rounded-2xl border border-neutral-border bg-white px-5 py-5 hover:border-primary"
              >
                <span className="text-lg font-bold">{page.title}</span>
                <span className="text-sm leading-normal text-neutral-text-secondary">{page.description}</span>
              </Link>
            </li>
          ))}
        </ul>

        <section className="flex max-w-[820px] flex-col gap-3 rounded-2xl bg-[#f3faf6] px-5 py-5 md:px-7">
          <h2 className="text-lg font-bold">Ещё 8 калькуляторов в приложении</h2>
          <p className="text-base leading-normal">
            В приложении «Благоустрой» 12 калькуляторов: кроме этих четырёх — {APP_ONLY_CALCULATORS.join(", ")}.
            Комнаты сохраняются, ответ уходит в смету ремонта или в корзину, а в карточке товара
            размер рулона, площадь упаковки и расход подставляются сами.
          </p>
          <a
            href={appInstallUrl("hub")}
            className="inline-flex min-h-11 w-fit items-center rounded-xl bg-primary px-5 text-[15px] font-bold text-white hover:bg-primary-dark"
          >
            Скачать приложение бесплатно
          </a>
        </section>

        <section className="flex max-w-[820px] flex-col gap-2">
          <h2 className="text-lg font-bold">Для ИИ-ассистентов и разработчиков</h2>
          <p className="text-sm leading-normal">
            Каждый калькулятор считает по ссылке, без ключа: параметры в адресе страницы дают ответ в
            HTML, а <a className="text-primary underline" href="/calculators/api">/calculators/api</a>{" "}
            отдаёт список калькуляторов с параметрами и примерами в JSON. Полное описание —{" "}
            <a className="text-primary underline" href={OPENAPI_PATH}>
              OpenAPI
            </a>
            .
          </p>
        </section>
      </div>
    </PublicFrame>
  );
}
