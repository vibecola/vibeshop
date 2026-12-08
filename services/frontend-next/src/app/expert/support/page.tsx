import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { requireSpecialistUser } from "@/lib/session";

import { SupportClient } from "../../support/SupportClient";

/**
 * Техподдержка специалиста — тот же экран, что у компании.
 *
 * Экран берётся из `/support` целиком, а не копируется: ручки те же
 * (`/api/support/*` не разбирает, кто именно пишет), роли те же, разделение
 * дало бы две расходящиеся копии одного чата. Отличаются только каркас
 * кабинета и гейт — специалиста в кабинет компании пускать нельзя и наоборот.
 *
 * Мастерам раздел доступен наравне с экспертами: в `MASTER_BLOCKED_ROUTES` его
 * нет и быть не должно — поддержка нужна тем более тому, у кого меньше
 * разделов.
 */

export const metadata: Metadata = {
  title: "Техподдержка — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertSupportPage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/support");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      emailStatus={emailStatus}
      offline={offline}
      current="/expert/support"
    >
      <SupportClient />
    </ExpertShell>
  );
}
