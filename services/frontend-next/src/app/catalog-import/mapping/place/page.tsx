import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { PlacementBoard } from "@/components/catalog-import/PlacementBoard";
import { UiProviders } from "@/components/ui/UiProviders";
import { cabinetImportScope } from "@/lib/catalog-import-scope";
import { requireCompanyUser } from "@/lib/session";

/**
 * Разложить по полкам — /catalog-import/mapping/place?folder=<ключ папки>.
 *
 * Сюда ведут очередь категорий (после выбора раздела и по жёлтой отметке у
 * папки) и пульт импорта. Без папки в адресе раскладывать нечего — обратно в
 * очередь.
 */

export const metadata: Metadata = {
  title: "Разложить по полкам — Кабинет компании",
  robots: { index: false, follow: false },
};

export default async function PlacementPage({
  searchParams,
}: {
  searchParams: Promise<{ folder?: string }>;
}) {
  const { folder } = await searchParams;
  if (!folder) redirect("/catalog-import/mapping");

  const { user, company, emailStatus, offline } = await requireCompanyUser("/catalog-import/mapping");

  return (
    <UiProviders>
      <CabinetShell
        user={user}
        company={company}
        current="/catalog-import"
        emailStatus={emailStatus}
        offline={offline}
      >
        {company ? (
          <PlacementBoard scope={cabinetImportScope(company.id)} folder={folder} />
        ) : (
          <div className="mx-auto w-full max-w-5xl px-4 py-6">
            <h1 className="text-2xl font-bold text-neutral-text">Разложить по полкам</h1>
            <p className="mt-3 rounded-xl border border-neutral-border bg-white p-4 text-sm text-neutral-text-secondary">
              Данные о компании временно недоступны. Обновите страницу через минуту.
            </p>
          </div>
        )}
      </CabinetShell>
    </UiProviders>
  );
}
