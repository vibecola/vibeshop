import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { MappingQueue } from "@/components/catalog-import/MappingQueue";
import { UiProviders } from "@/components/ui/UiProviders";
import { cabinetImportScope } from "@/lib/catalog-import-scope";
import { requireCompanyUser } from "@/lib/session";

/**
 * Очередь категорий — /catalog-import/mapping (NEC-544).
 *
 * Отдельный адрес, а не блок на пульте, и это осознанно. Очередь бывает
 * длиной в сто с лишним папок, разбирают её подряд и подолгу, а пульт отвечает
 * на вопрос «работает или нет» и должен помещаться на экран целиком. Связывает
 * их не меню, а разбор ошибок импорта: третий исход в `IssuesReport` («ждёт
 * категории», не ошибка) ведёт сюда прямой ссылкой.
 *
 * Данные грузятся в браузере: очередь меняется от каждого нажатия на этой же
 * странице, и серверный первый кадр устарел бы к третьему выбору.
 */

export const metadata: Metadata = {
  title: "Куда положить товары — Кабинет компании",
  robots: { index: false, follow: false },
};

export default async function CatalogMappingPage() {
  const { user, company, emailStatus, offline } =
    await requireCompanyUser("/catalog-import/mapping");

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
          <MappingQueue
            scope={cabinetImportScope(company.id)}
            intro="В вашей выгрузке товары разложены по своим папкам. Скажите, какой полке нашего каталога отвечает каждая из них. Товары лягут туда, куда вы укажете."
          />
        ) : (
          <div className="mx-auto w-full max-w-5xl px-4 py-6">
            <h1 className="text-2xl font-bold text-neutral-text">Куда положить товары</h1>
            <p className="mt-3 rounded-xl border border-neutral-border bg-white p-4 text-sm text-neutral-text-secondary">
              Данные о компании временно недоступны. Обновите страницу через минуту.
            </p>
          </div>
        )}
      </CabinetShell>
    </UiProviders>
  );
}
