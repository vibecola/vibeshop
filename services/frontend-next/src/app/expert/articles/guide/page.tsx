import type { Metadata } from "next";
import Link from "next/link";

import { ArticleBlocks } from "@/components/articles/ArticleBlocks";
import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { Icon } from "@/components/icons";
import { guideBlocks } from "@/content/articles-guide";
import { requireSpecialistUser } from "@/lib/session";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Инструкция «Как писать статьи» — порт `templates/experts/articles_guide.html`
 * и `static/js/articles-guide.js` (NEC-523).
 *
 * Последний адрес раздела статей, который отвечал FastAPI: список, новая статья
 * и редактор переехали раньше, а справка к ним осталась — и ссылка из кабинета
 * уводила человека в старый кабинет с бургером, без нижней панели.
 *
 * Гейт тот же, что у остального раздела. Мастеру адрес закрыт не отдельным
 * правилом, а тем же `MASTER_BLOCKED_ROUTES`: `/expert/articles/guide` начинается
 * с `/expert/articles/`, статей у мастера нет, и инструкция к тому, чего нет,
 * была бы обещанием.
 *
 * Экрана здесь нет — есть документ, и рисует его `ArticleBlocks`, тот же
 * рендерер, что даёт предпросмотр в редакторе. Почему документом, а не готовой
 * разметкой (как инструкция по импорту каталога), разобрано в
 * `content/articles-guide.ts`: эта инструкция собрана из блоков, о которых
 * рассказывает, и вторая правда о том, как выглядит врезка, разошлась бы с
 * первой на ближайшей правке отступа.
 *
 * Данных из браузера не приходит вовсе, поэтому страница целиком серверная:
 * клиентского узла на ней нет ни одного.
 */

export const metadata: Metadata = {
  title: "Как писать статьи — Кабинет специалиста",
  robots: { index: false, follow: false },
};

// Страница персональная: меню и баннеры зависят от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function ArticlesGuidePage() {
  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    "/expert/articles/guide",
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/articles"
      emailStatus={emailStatus}
      offline={offline}
    >
      {/* Колонка уже, чем у списка статей: там таблица строк, здесь сплошной
          текст. Строка длиной в тысячу пикселей теряется на возврате к началу,
          и читать инструкцию про то, как писать, в такой строке — насмешка. */}
      <PageColumn width="narrow">
        <div>
          <Link
            href="/expert/articles"
            className="-ml-1 inline-flex h-9 items-center gap-1 rounded-lg px-1 text-[13px] font-bold text-neutral-text-secondary transition-colors md:hover:text-primary"
          >
            <Icon name="chevron_left" className="text-xl" />
            Мои статьи
          </Link>
          <h1 className="mt-1 text-[28px] font-bold leading-tight tracking-tight text-neutral-text md:text-4xl">
            Как писать статьи
          </h1>
          <p className="mt-1.5 text-[15px] leading-normal text-neutral-text-secondary">
            Разбор всех блоков редактора: что для чего и где применить.
          </p>
        </div>

        {/* Белая подложка обязательна: блоки статьи нарисованы под светлый фон,
            и на сером фоне кабинета половина из них теряет края. Ровно то же
            делал старый шаблон. */}
        <article className="rounded-xl border border-gray-100 bg-white px-4 py-6 shadow-sm md:px-8 md:py-8">
          <ArticleBlocks blocks={guideBlocks()} />
        </article>

        {/* Кнопки под текстом, а не в шапке. Инструкцию открывают, чтобы
            написать; решение писать созревает к концу чтения, и кнопка обязана
            стоять там, где текст кончился, — а не уехать вверх на девять
            экранов прокрутки. */}
        <div className="flex flex-col gap-2.5 sm:flex-row">
          <Link
            href="/expert/articles/new"
            className="flex h-12 items-center justify-center gap-2 rounded-xl bg-primary px-6 text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-primary-dark"
          >
            <Icon name="edit_note" className="text-xl" />
            Написать статью
          </Link>
          <Link
            href="/expert/articles"
            className="flex h-12 items-center justify-center gap-2 rounded-xl border border-gray-200 bg-white px-6 text-[15px] font-bold text-neutral-text-secondary transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-gray-50"
          >
            <Icon name="article" className="text-xl" />
            Мои статьи
          </Link>
        </div>
      </PageColumn>
    </ExpertShell>
  );
}
