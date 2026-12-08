import type { Metadata } from "next";

import { LegalDocument } from "@/components/legal/LegalDocument";
import { html } from "@/content/legal/app-terms";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata({
  path: "/app/terms",
  title: "Пользовательское соглашение приложения «Благоустрой»",
  description:
    "Пользовательское соглашение мобильного приложения «Благоустрой»: условия использования, права и обязанности сторон.",
  og: false,
});

export default function AppTermsPage() {
  return <LegalDocument html={html} behaviour="toc" />;
}
