import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { ChangelogList } from "@/components/changelog/ChangelogList";
import { requireCompanyUser } from "@/lib/session";

/**
 * «Что нового» для кабинета компании. Лента из `lib/changelog.ts`, отобранная
 * по аудитории; у эксперта и админа те же страницы под своими адресами.
 */

export const metadata: Metadata = {
  title: "Что нового",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function WhatsNewPage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/whats-new");

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/whats-new"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ChangelogList audience="company" features={{ procurement: Boolean(user.procurement) }} />
    </CabinetShell>
  );
}
