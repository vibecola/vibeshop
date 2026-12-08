import type { Metadata } from "next";

import { LegalDocument } from "@/components/legal/LegalDocument";
import { html } from "@/content/legal/delete-account";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata({
  path: "/delete-account",
  title: "Удаление аккаунта и данных — Благоустрой",
  description:
    "Как удалить аккаунт «Благоустрой» и связанные с ним данные: порядок запроса, сроки удаления и что именно удаляется.",
  og: false,
});

export default function DeleteAccountPage() {
  return <LegalDocument html={html} behaviour="lang" />;
}
