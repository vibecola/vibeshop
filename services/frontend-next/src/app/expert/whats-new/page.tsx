import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { ChangelogList } from "@/components/changelog/ChangelogList";
import { requireSpecialistUser } from "@/lib/session";

/**
 * «Что нового» для кабинета специалиста. Мастер и эксперт видят разные
 * записи: у них разные разделы, и лента отбирается по роли из карточки.
 */

export const metadata: Metadata = {
  title: "Что нового — Кабинет эксперта",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertWhatsNewPage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/whats-new");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/whats-new"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ChangelogList
        audience={specialist?.role === "master" ? "master" : "expert"}
        features={{ procurement: Boolean(user.procurement) }}
      />
    </ExpertShell>
  );
}
