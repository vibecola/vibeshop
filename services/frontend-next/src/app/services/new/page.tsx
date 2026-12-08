import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { ServiceEditorLoader } from "@/components/company-services/ServiceEditorLoader";
import { requireCompanyUser } from "@/lib/session";

/** Новая услуга — /services/new. После «Создать» страница переходит на /services/{id}. */

export const metadata: Metadata = {
  title: "Новая услуга — Кабинет компании",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function NewServicePage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/services/new");

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/services"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ServiceEditorLoader scope="me" serviceId={null} />
    </CabinetShell>
  );
}
