import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { RequestRedirect } from "@/components/expert-procurement/RequestRedirect";
import { LockedScreen } from "@/components/expert-procurement/ui";
import { requireSpecialistUser } from "@/lib/session";

/**
 * Старый адрес экрана заявки: он стоит в письмах и пушах, отправленных до того,
 * как заявки ушли с экранов дизайнера. Ведёт на проект заявки.
 */

export const metadata: Metadata = {
  title: "Проект комплектации — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertProcurementRequestPage({
  params,
}: {
  params: Promise<{ requestId: string }>;
}) {
  const { requestId } = await params;
  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    `/expert/procurement/requests/${requestId}`,
  );
  if (!/^[1-9]\d{0,9}$/.test(requestId)) notFound();

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/procurement"
      emailStatus={emailStatus}
      offline={offline}
    >
      {specialist?.is_verified === false ? (
        <LockedScreen />
      ) : (
        <RequestRedirect requestId={Number(requestId)} />
      )}
    </ExpertShell>
  );
}
