import type { Metadata } from "next";

import { LegalDocument } from "@/components/legal/LegalDocument";
import { html } from "@/content/legal/privacy";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata({
  path: "/privacy",
  title: "Политика конфиденциальности — Благоустрой",
  description:
    "Политика конфиденциальности сервиса «Благоустрой»: какие персональные данные мы собираем, зачем и как их защищаем.",
  // В шаблоне у этой страницы блока Open Graph не было — только description и
  // canonical. Не добавляем: карточка политики в мессенджере никому не нужна,
  // а расхождение с прежней выдачей было бы изменением, о котором не просили.
  og: false,
});

export default function PrivacyPage() {
  return <LegalDocument html={html} behaviour="toc" />;
}
