import type { Metadata } from "next";
import Link from "next/link";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { requireAdminUser } from "@/lib/session";

import { GenerationHistory } from "./GenerationHistory";

export const metadata: Metadata = {
  title: "История ИИ-генераций — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function GenerationHistoryPage() {
  const { user } = await requireAdminUser("/admin/ai-generation/history");

  return (
    <AdminShell user={user} current="/admin/ai-generation">
      <AdminPage
        fill
        title="История ИИ-генераций"
        breadcrumbs={
          <Link className="self-start text-sm font-medium text-primary hover:underline" href="/admin/ai-generation">
            ИИ-генерация
          </Link>
        }
      >
        <GenerationHistory />
      </AdminPage>
    </AdminShell>
  );
}
