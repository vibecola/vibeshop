import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { NewProjectClient } from "@/components/expert-procurement/NewProjectClient";
import { LockedScreen } from "@/components/expert-procurement/ui";
import { requireSpecialistUser } from "@/lib/session";

export const metadata: Metadata = {
  title: "Новый проект — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertProcurementNewPage() {
  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    "/expert/procurement/new",
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/procurement"
      emailStatus={emailStatus}
      offline={offline}
      editor
    >
      {specialist?.is_verified === false ? (
        <LockedScreen />
      ) : (
        <NewProjectClient
          profilePhone={specialist?.phone_number?.trim() ?? ""}
          profileCityId={specialist?.cities?.[0] ? String(specialist.cities[0].id) : ""}
        />
      )}
    </ExpertShell>
  );
}
