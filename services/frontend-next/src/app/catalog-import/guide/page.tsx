import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { GuideBehaviour } from "@/components/catalog-import/GuideBehaviour";
import { guideHtml } from "@/content/catalog-import-guide";
import { assetQuery } from "@/lib/env";
import { requireCompanyUser } from "@/lib/session";

/**
 * Инструкция по импорту — /catalog-import/guide (NEC-544).
 *
 * Последний адрес раздела, который отвечал FastAPI. Экрана здесь нет: есть
 * документ, и он переехал строкой готовой разметки (`content/catalog-import-guide`)
 * по тому же правилу, что и юридические тексты. Тысяча строк с тринадцатью
 * скриншотами, таблицей полей и списком частых вопросов; переписывание в JSX
 * ничего не улучшает, а инструкцию, по которой человек заполняет файл, тихо
 * поменять позволяет на каждой строке.
 *
 * Инструкция в основном про ФАЙЛ: у файла есть шаблон, колонки и правила
 * заполнения, а у источника по ссылке одно поле. Но первый раздел (`#link`)
 * про ссылку: какие выгрузки мы читаем и где их берут. На него ведёт «Где
 * взять ссылку» из формы источника, и без него человек вставлял адрес
 * каталога магазина.
 *
 * `assetQuery()` вызывается здесь, а не в клиенте: `ASSET_VERSION` есть только
 * на сервере, и в браузере ссылки на скриншоты разошлись бы с серверной
 * разметкой ровно тогда, когда кэш-бастинг включён.
 */

export const metadata: Metadata = {
  title: "Как загрузить товары — инструкция",
  robots: { index: false, follow: false },
};

export default async function CatalogImportGuidePage() {
  const { user, company, emailStatus, offline } =
    await requireCompanyUser("/catalog-import/guide");

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/catalog-import"
      emailStatus={emailStatus}
      offline={offline}
    >
      <div dangerouslySetInnerHTML={{ __html: guideHtml(assetQuery()) }} />
      <GuideBehaviour />
    </CabinetShell>
  );
}
