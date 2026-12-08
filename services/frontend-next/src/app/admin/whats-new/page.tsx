import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { ChangelogList } from "@/components/changelog/ChangelogList";
import { requireAdminUser } from "@/lib/session";

/** «Что нового» для админки: записи с аудиторией `admin`. */

export const metadata: Metadata = {
  title: "Что нового — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminWhatsNewPage() {
  const { user } = await requireAdminUser("/admin/whats-new");

  return (
    <AdminShell user={user} current="/admin/whats-new">
      <ChangelogList audience="admin" />
    </AdminShell>
  );
}
