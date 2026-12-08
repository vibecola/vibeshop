import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { ServiceEditorLoader } from "@/components/company-services/ServiceEditorLoader";
import { requireCompanyUser } from "@/lib/session";

/** Страница одной услуги — /services/{id}. */

export const metadata: Metadata = {
  title: "Услуга — Кабинет компании",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ServicePage({
  params,
}: {
  params: Promise<{ serviceId: string }>;
}) {
  const { serviceId } = await params;
  if (!/^\d+$/.test(serviceId)) notFound();

  const { user, company, emailStatus, offline } = await requireCompanyUser(
    `/services/${serviceId}`,
  );

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/services"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ServiceEditorLoader scope="me" serviceId={Number(serviceId)} />
    </CabinetShell>
  );
}
