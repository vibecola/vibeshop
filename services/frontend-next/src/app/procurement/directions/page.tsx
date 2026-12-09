import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { DirectionsClient } from "@/components/company-procurement/DirectionsClient";
import { LockedScreen } from "@/components/expert-procurement/ui";
import { requireCompanyUser } from "@/lib/session";

/** «Что вы можете предложить?»: направления, по которым компании приходят заявки. */

export const metadata: Metadata = {
  title: "Направления компании — Кабинет компании",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function CompanyDirectionsPage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/procurement/directions");
  const locked = company?.is_verified === false || company?.is_published === false;

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/procurement"
      emailStatus={emailStatus}
      offline={offline}
    >
      {locked ? <LockedScreen audience="company" /> : <DirectionsClient />}
    </CabinetShell>
  );
}
