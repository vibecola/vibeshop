/* eslint-disable @next/next/no-img-element */
"use client";

import Link from "next/link";

import { Icon } from "@/components/icons";
import { shortDate, viewsLabel, type ArticleDoc } from "@/lib/articles";
import { articleEditHref, type ArticlesScope } from "@/lib/articles-scope";
import { StatusPill } from "@/components/cabinet/StatusPill";

/**
 * Строка списка статей.
 *
 * Строка, а не плитка, и это решение про телефон. Плитка с обложкой 16:9
 * показывает на 390px полторы статьи за экран, строка с превью 88×66 — пять.
 * Второго вида (переключателя «плитки / список» из старого экрана) здесь нет
 * намеренно: он был единственным способом сделать список читаемым на телефоне,
 * а теперь читаемым он стал по умолчанию.
 *
 * Состояние написано словом в пилюле, а не только цветом: «синее» и «серое»
 * ничего не говорят тому, кто видит экран впервые.
 *
 * У черновика без обложки это сказано прямо в строке. Обложка нужна для
 * публикации (`_check_publishable` в api-server), и узнать об этом лучше здесь,
 * чем нажав «Опубликовать» и получив отказ.
 */

type Props = {
  scope: ArticlesScope;
  article: ArticleDoc;
  onMenu: (article: ArticleDoc) => void;
};

export function ArticleRow({ scope, article, onMenu }: Props) {
  const published = article.is_published === true;
  const title = article.title?.trim() || "Без названия";
  const views = article.views_count ?? 0;

  // Имя автора стоит первым и только там, где авторы разные: в списке редакции
  // соседние строки писали разные люди, и без имени они неразличимы. В
  // кабинете автор один, и подпись повторяла бы шапку страницы.
  const author = scope.authorField ? (article.specialist_name ?? "") : "";

  const meta = published
    ? [
        author,
        shortDate(article.created_at),
        `${article.reading_minutes || 1} мин`,
        viewsLabel(views),
      ]
    : [
        author,
        shortDate(article.created_at),
        ...(article.cover_url ? [] : ["нет обложки"]),
      ];

  return (
    <div className="flex items-center gap-3 border-b border-gray-100 py-3 pl-3 pr-1 last:border-b-0 dark:border-gray-700">
      <Link
        href={articleEditHref(scope, article.id)}
        className="flex min-w-0 flex-1 items-center gap-3"
      >
        {article.cover_url ? (
          <img
            src={article.cover_url}
            alt=""
            loading="lazy"
            className="h-[66px] w-[88px] shrink-0 rounded-lg bg-[#f0f2f4] object-cover dark:bg-gray-800"
          />
        ) : (
          <span className="flex h-[66px] w-[88px] shrink-0 items-center justify-center rounded-lg border border-dashed border-gray-300 bg-[#f6f7f8] dark:border-gray-600 dark:bg-gray-800">
            <Icon name="image" className="text-[22px] text-gray-300 dark:text-gray-600" />
          </span>
        )}

        <span className="flex min-w-0 flex-1 flex-col gap-1.5">
          <span className="line-clamp-2 text-[15px] font-bold leading-[1.35] text-neutral-text dark:text-white">
            {title}
          </span>
          <span className="flex flex-wrap items-center gap-1.5">
            <StatusPill state={published ? "published" : "draft"} />
            <span className="text-xs text-neutral-text-secondary dark:text-gray-400">
              {meta.filter(Boolean).join(" · ")}
            </span>
          </span>
        </span>
      </Link>

      <button
        type="button"
        onClick={() => onMenu(article)}
        aria-label={`Действия: ${title}`}
        className="flex size-11 shrink-0 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-gray-100 hover:text-neutral-text dark:hover:bg-gray-700"
      >
        <Icon name="more_vert" className="text-[22px]" />
      </button>
    </div>
  );
}
