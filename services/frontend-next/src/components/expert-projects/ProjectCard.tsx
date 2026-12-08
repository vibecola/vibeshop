"use client";

import { Icon } from "@/components/icons";
import type { ProjectScope } from "@/lib/expert-project-scope";
import type { ProjectDoc } from "@/lib/expert-projects";
import { StatusPill } from "@/components/cabinet/StatusPill";
import Link from "next/link";

/**
 * Плитка работы в ленте: обложка, под ней название и описание.
 *
 * **Ссылка — вся плитка, а не строчка «Редактировать» в углу.** Открыть работу
 * это единственное, что с плиткой можно сделать, а на телефоне ширина колонки —
 * половина экрана: отдельная ссылка внизу занимала бы целую строку под то, ради
 * чего сюда и нажимают. Ссылка обычная, а не `next/link`: редактор — отдельный
 * документ, и переход туда полной навигацией это ровно то, на что рассчитан
 * возврат из bfcache в списке.
 *
 * **Плашки «Опубликован» нет.** Опубликован — ожидаемое состояние, и полсотни
 * одинаковых плашек подряд не сообщают ничего; помечены исключения. Черновик —
 * тремя сигналами сразу: пунктирная рамка, приглушённая обложка и плашка,
 * потому что плитка мелкая, и любой из них по отдельности теряется на быстрой
 * прокрутке. Опубликованная, но скрытая от людей работа (`is_public: false`,
 * NEC-412) — жёлтой рамкой и плашкой «Не виден людям»: почему, говорит
 * редактор. То же правило и те же цвета, что у плитки товара: два списка
 * кабинета не могут по-разному отвечать на вопрос «это видно людям?».
 *
 * **Описание печатается на любой ширине, ровно в две строки.** Раньше на
 * телефоне его не было вовсе: считалось, что в колонке шириной 175 точек мелкий
 * текст под названием только шумит, а работу узнают по обложке. На живой ленте
 * вышло наоборот: у работ названия вида «Квартира на Пушкинской», и без описания
 * половина плиток телефона отличается друг от друга только фотографией. Две
 * строки дают то, чего не даёт обложка: что за работа и что в ней сделано.
 * Кегль на телефоне на ступень мельче названия, а не равен ему: описание тут
 * подпись, и спорить с названием за внимание ему нельзя.
 *
 * Числа товаров на карточке интерьера НЕТ, хотя поле `product_count` в индексе
 * есть и просится сюда. Раньше оно врало: индексатор считал строки связи и не
 * смотрел на `products.deleted_at`, а карточку проекта api-server отдаёт уже
 * без удалённых товаров, и в базе были интерьеры, где индекс обещал два товара,
 * а редактор показывал пустой раздел. Индексатор это чинит
 * (`_PROJECT_PRODUCT_COUNT_SQL` в `app/typesense/sync.py`), так что строку можно
 * вернуть одной правкой: число будет верным для тех проектов, которые уже
 * попали в индекс после этой починки.
 */
export function ProjectCard({
  project,
  scope,
}: {
  project: ProjectDoc;
  scope: ProjectScope;
}) {
  const name = project.name || "Без названия";
  const draft = project.is_published !== true;
  const hidden = !draft && project.is_public === false;

  return (
    <Link prefetch={false}
      href={`${scope.listHref}/${project.id}/edit`}
      title={name}
      className={`group flex flex-col overflow-hidden rounded-xl border transition-shadow duration-base ease-out md:transition-all md:hover:-translate-y-1 ${
        draft
          ? "border-dashed border-gray-300 bg-gray-50"
          : hidden
            ? "border-amber-300 bg-white md:hover:shadow-md"
            : "border-gray-100 bg-white shadow-sm md:hover:shadow-md"
      }`}
    >
      <div className="relative aspect-[4/3] w-full overflow-hidden bg-[#f0f2f4]">
        {project.thumbnail_url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={project.thumbnail_url}
            alt=""
            loading="lazy"
            className="size-full object-cover md:transition-transform md:duration-drift md:group-hover:scale-105"
          />
        ) : (
          <div className="flex size-full items-center justify-center">
            <Icon
              name={scope.list.icon}
              className="text-4xl text-gray-300 md:text-5xl"
            />
          </div>
        )}

        {draft ? (
          <>
            {/* Вуаль поверх обложки, а не opacity на всей плитке: название
                черновика читать надо так же, как у остальных. */}
            <span
              className="pointer-events-none absolute inset-0 bg-gray-50/55"
              aria-hidden="true"
            />
            <StatusPill state="draft" overlay className="absolute left-1.5 top-1.5 z-10" />
          </>
        ) : null}

        {hidden ? (
          <>
            <span
              className="pointer-events-none absolute inset-0 bg-white/40"
              aria-hidden="true"
            />
            <StatusPill
              state="hidden"
              overlay
              className="absolute left-1.5 top-1.5 z-10 max-w-[calc(100%-12px)]"
            />
          </>
        ) : null}
      </div>

      <div className="flex flex-1 flex-col gap-1 p-2.5 md:gap-1.5 md:p-4">
        <h3 className="line-clamp-2 text-[13px] font-bold leading-[17px] text-neutral-text md:text-[15px] md:leading-5">
          {name}
        </h3>
        {project.description ? (
          <p className="line-clamp-2 text-[11px] leading-[15px] text-neutral-text-secondary md:text-sm md:leading-5">
            {project.description}
          </p>
        ) : null}
      </div>
    </Link>
  );
}
