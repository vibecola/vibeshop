import type { Metadata } from "next";

import { JsonLd } from "@/components/JsonLd";
import { LegalDocument } from "@/components/legal/LegalDocument";
import { html } from "@/content/legal/about";
import { ORGANIZATION, SITE, breadcrumbs } from "@/lib/schema";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata({
  path: "/about",
  title: "О проекте — Благоустрой",
  description:
    "О проекте «Благоустрой»: приложение для ремонта и дизайна интерьера от журнала «БЛАГОустройство». Контакты и реквизиты — ИП Скорикова С.С., ИНН 616843421207.",
  ogDescription: "Кто стоит за «Благоустроем», как устроен сервис и как с нами связаться.",
});

export default function AboutPage() {
  return (
    <>
      {/* Реквизиты дублируем в разметке: «О проекте» — тот адрес, по которому
          поисковики и AI-движки ищут сведения о владельце сайта. */}
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "AboutPage",
          "@id": `${SITE}/about#page`,
          url: `${SITE}/about`,
          name: "О проекте — Благоустрой",
          inLanguage: "ru-RU",
          about: ORGANIZATION,
        }}
      />
      {/* Хлебные крошки отдельным блоком: у BreadcrumbList своя рич-сниппет-фича
          в выдаче, и Google читает её независимо от AboutPage выше. На главной
          такого блока нет и быть не должно — она сама корень. */}
      <JsonLd data={breadcrumbs([["О проекте", "/about"]])} />
      <LegalDocument html={html} />
    </>
  );
}
