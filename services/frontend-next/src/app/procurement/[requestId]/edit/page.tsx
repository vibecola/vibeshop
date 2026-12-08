import type { Metadata } from "next";

import { RequestPage, type RequestPageProps } from "../RequestPage";

export const metadata: Metadata = {
  title: "Предложение дизайнеру — Кабинет компании",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default function CompanyProcurementEditPage(props: RequestPageProps) {
  return <RequestPage {...props} editing />;
}
