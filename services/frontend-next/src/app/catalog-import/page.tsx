import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { ImportDashboard } from "@/components/catalog-import/ImportDashboard";
import { UiProviders } from "@/components/ui/UiProviders";
import { cabinetImportScope } from "@/lib/catalog-import-scope";
import { assetQuery } from "@/lib/env";
import { requireCompanyUser } from "@/lib/session";

/**
 * Импорт каталога — /catalog-import (NEC-544).
 *
 * Не порт `companies/db_load.html`, а замена. Прежний экран был мастером
 * загрузки файла со списком задач под ним, и на вопрос «мой каталог сейчас
 * обновляется или нет» не отвечал вовсе: ответ лежал на соседнем адресе
 * `/catalog-import/feeds`, за вкладкой, о которой компания не знала. Разбор
 * инцидента NEC-540 показал, во что это обходится: не поняв, работает ли общий
 * фид, компания завела ДЕВЯТЬ источников по одному на категорию, каждый с
 * удалением пропавших товаров. Плохой экран стал причиной потери данных.
 *
 * Поэтому направление макета B «пульт»: сверху состояние каталога, ниже
 * источники, история третьим планом. Ленты сюда же и переехали — отдельного
 * `/catalog-import/feeds` больше нет, у одного вопроса одно место.
 *
 * Сам пульт лежит в `components/catalog-import/ImportDashboard`: тот же экран
 * открывает админ по `/admin/companies/{id}/catalog-import`, и различие
 * целиком в области (`ImportScope`).
 *
 * Данные грузятся в браузере. Первый кадр с сервера здесь был бы снимком,
 * устаревшим к моменту гидратации: разбор фида Tilda в проде занимает 400 мс,
 * то есть заканчивается раньше, чем страница дойдёт до экрана.
 */

export const metadata: Metadata = {
  title: "Импорт каталога — Кабинет компании",
  robots: { index: false, follow: false },
};

export default async function CatalogImportPage() {
  const { user, company, emailStatus, offline } =
    await requireCompanyUser("/catalog-import");

  return (
    <UiProviders>
      <CabinetShell
        user={user}
        company={company}
        current="/catalog-import"
        emailStatus={emailStatus}
        offline={offline}
      >
        {/* Компания неизвестна — api-server не ответил. Пульт без неё показать
            нечего: и задачи, и ленты берут её идентификатор. */}
        {company ? (
          <ImportDashboard
            scope={cabinetImportScope(company.id)}
            assetVersion={assetQuery()}
            intro="Товары попадают на витрину по ссылке с вашего сайта или из таблицы. Здесь видно, что приехало и что нет."
          />
        ) : (
          <div className="mx-auto w-full max-w-5xl px-4 py-6">
            <h1 className="text-2xl font-bold text-neutral-text">Импорт каталога</h1>
            <p className="mt-3 rounded-xl border border-neutral-border bg-white p-4 text-sm text-neutral-text-secondary">
              Данные о компании временно недоступны. Обновите страницу через минуту.
            </p>
          </div>
        )}
      </CabinetShell>
    </UiProviders>
  );
}
