import type { Metadata } from "next";

import { LegalDocument } from "@/components/legal/LegalDocument";
import { html } from "@/content/legal/app-privacy";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata({
  path: "/app/privacy",
  title: "Политика конфиденциальности приложения «Благоустрой»",
  description:
    "Политика конфиденциальности мобильного приложения «Благоустрой»: какие данные обрабатывает приложение и как ими управлять.",
  og: false,
});

export default function AppPrivacyPage() {
  return <LegalDocument html={html} behaviour="toc" />;
}
