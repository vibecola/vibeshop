import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { CompanyCrumbs } from "@/components/admin/CompanyCrumbs";
import { ImportDashboard } from "@/components/catalog-import/ImportDashboard";
import { UiProviders } from "@/components/ui/UiProviders";
import { adminImportScope } from "@/lib/catalog-import-scope";
import { assetQuery } from "@/lib/env";
import { requireAdminUser } from "@/lib/session";

/**
 * Импорт каталога одной компании — /admin/companies/{id}/catalog-import.
 *
 * Тот же пульт, что видит сама компания (NEC-544). Прежде здесь был свой
 * экран: список задач импорта, без единого источника и без очереди категорий.
 * Админ, пришедший разбираться, почему у компании не обновляются товары, не
 * видел ни расписания лент, ни того, что половина каталога ждёт сопоставления,
 * то есть не видел ровно того, в чём беда обычно и заключалась. Подпись под
 * заголовком обещала «тот же интерфейс, что видит она сама», и это было
 * неправдой; теперь это тот же файл.
 *
 * Что ушло вместе со старым экраном: фильтр истории по исходу задачи
 * («успешные», «с замечаниями», «ошибки») и отдельная кнопка «Шаблон XLSX».
 * Первый не переехал, потому что история на пульте отвечает на другой вопрос —
 * «что было с моим каталогом», а не «покажи мне все падения»; понадобится —
 * появится сразу в обоих кабинетах. Шаблон живёт в мастере загрузки, там же,
 * где он нужен.
 *
 * Нечисловой id отсекается сразу, по той же причине, что и в карточке компании.
 *
 * `assetQuery()` вызывается здесь, а не в клиенте: ASSET_VERSION живёт только
 * на сервере, и в браузере ссылка на шаблон разошлась бы с серверной разметкой.
 */

export const metadata: Metadata = {
  title: "Импорт каталога компании — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCompanyCatalogImportPage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();

  const { user } = await requireAdminUser(`/admin/companies/${companyId}/catalog-import`);
  const id = Number(companyId);

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/companies">
        <ImportDashboard
          scope={adminImportScope(id)}
          assetVersion={assetQuery()}
          breadcrumbs={<CompanyCrumbs key="crumbs" companyId={id} current="Импорт каталога" />}
          intro="Откуда приезжают товары компании и что из них не доехало. Тот же экран, что видит она сама."
        />
      </AdminShell>
    </UiProviders>
  );
}
