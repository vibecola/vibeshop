import type { Metadata } from "next";

import { LegalDocument } from "@/components/legal/LegalDocument";
import { html } from "@/content/legal/terms";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata({
  path: "/terms",
  title: "Пользовательское соглашение — Благоустрой",
  description:
    "Пользовательское соглашение сервиса «Благоустрой»: условия использования платформы для клиентов, компаний, экспертов и мастеров.",
  og: false,
});

export default function TermsPage() {
  return <LegalDocument html={html} behaviour="toc" />;
}
