import type { Metadata } from "next";
import Link from "next/link";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { AiGenerationClient } from "./AiGenerationClient";

/**
 * ИИ-генерация фото — /admin/ai-generation.
 *
 * Экран собирает в одно место то, что живёт в двух сервисах: промпты, цена и
 * рубильник генерации отвечают из `photo_generation`, минимум пополнения и
 * рубильник пополнения из платежей. Человек приходит сюда с одним вопросом,
 * поэтому и экран один.
 *
 * Всё грузится в браузере: данные здесь меняются тем же экраном, и серверная
 * загрузка означала бы, что после каждого сохранения половина цифр на экране
 * свежая, а половина из ответа, отданного до правки.
 */

export const metadata: Metadata = {
  title: "ИИ-генерация — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminAiGenerationPage() {
  const { user } = await requireAdminUser("/admin/ai-generation");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/ai-generation">
        <AdminPage
          title="ИИ-генерация"
          description="Мониторинг, промпты и цена для генерации фото"
          actions={
            <Link
              href="/admin/ai-generation/history"
              className="self-start rounded-xl border border-gray-200 bg-white px-4 py-2.5 text-sm font-semibold text-neutral-text hover:bg-gray-50"
            >
              История
            </Link>
          }
        >
          <AiGenerationClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
