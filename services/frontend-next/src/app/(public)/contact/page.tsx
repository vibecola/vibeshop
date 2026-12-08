import type { Metadata } from "next";

import { JsonLd } from "@/components/JsonLd";
import { LegalDocument } from "@/components/legal/LegalDocument";
import { html } from "@/content/legal/contact";
import { SITE, breadcrumbs, organization } from "@/lib/schema";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata({
  path: "/contact",
  title: "Контакты — Благоустрой",
  description:
    "Контакты «Благоустроя»: телефоны +7 928 226-94-08 (Max, WhatsApp, Telegram) и +7 918 555-32-98 (WhatsApp, Telegram), почта erablaga@mail.ru, реквизиты ИП Скорикова С.С.",
  ogDescription: "Телефоны, мессенджеры и почта для связи с командой «Благоустроя».",
});

export default function ContactPage() {
  return (
    <>
      {/* Тот же @id организации, что на /about и главной: для поисковика это
          одна и та же сущность, у которой здесь появляются телефоны. */}
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "ContactPage",
          "@id": `${SITE}/contact#page`,
          url: `${SITE}/contact`,
          name: "Контакты — Благоустрой",
          inLanguage: "ru-RU",
          about: organization({
            telephone: "+7 928 226-94-08",
            contactPoint: [
              {
                "@type": "ContactPoint",
                contactType: "customer support",
                telephone: "+7 928 226-94-08",
                email: "erablaga@mail.ru",
                availableLanguage: "ru",
              },
              {
                "@type": "ContactPoint",
                contactType: "sales",
                telephone: "+7 918 555-32-98",
                availableLanguage: "ru",
              },
            ],
          }),
        }}
      />
      <JsonLd data={breadcrumbs([["Контакты", "/contact"]])} />
      <LegalDocument html={html} />
    </>
  );
}
