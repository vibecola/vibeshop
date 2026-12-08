import type { Metadata } from "next";

import { RequestPage, type RequestPageProps } from "./RequestPage";

export const metadata: Metadata = {
  title: "Заявка дизайнера — Кабинет компании",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default function CompanyProcurementRequestPage(props: RequestPageProps) {
  return <RequestPage {...props} />;
}
