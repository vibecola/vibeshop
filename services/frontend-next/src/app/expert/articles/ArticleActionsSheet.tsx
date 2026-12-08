"use client";

import { useRef } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { shortDate, viewsLabel, type ArticleDoc } from "@/lib/articles";
import type { ArticlesScope } from "@/lib/articles-scope";

import { buildArticleActions, type ArticleHandlers } from "./actions";

/**
 * Действия над статьёй.
 *
 * Шапка повторяет строку списка — название и состояние. Шторка выезжает поверх
 * списка и закрывает как раз ту строку, из-под которой её вызвали; без
 * напоминания, о какой статье речь, «Удалить» становится ставкой.
 *
 * Набор берётся из `buildArticleActions`, а не собирается здесь заново.
 */

type Props = {
  scope: ArticlesScope;
  article: ArticleDoc | null;
  onClose: () => void;
  handlers: ArticleHandlers;
};

export function ArticleActionsSheet({ scope, article, onClose, handlers }: Props) {
  // Пока шторка уезжает вниз, в пропе уже `null`, а на экране она ещё видна —
  // держим последнюю статью, иначе из-под пальца уезжала бы пустая рамка.
  const shown = useRef<ArticleDoc | null>(null);
  if (article) shown.current = article;
  const current = article ?? shown.current;

  const actions = current ? buildArticleActions(scope, current, handlers) : [];
  const subtitle = current
    ? current.is_published
      ? [`Опубликована ${shortDate(current.created_at)}`, viewsLabel(current.views_count ?? 0)]
          .filter(Boolean)
          .join(" · ")
      : "Черновик"
    : "";

  return (
    <BottomSheet
      open={article !== null}
      onClose={onClose}
      title={current?.title?.trim() || "Без названия"}
      subtitle={subtitle || undefined}
    >
      <ul className="-mx-1 flex flex-col">
        {actions.map((action) => (
          <li key={action.key}>
            <button
              type="button"
              onClick={() => {
                onClose();
                action.run();
              }}
              className={`flex min-h-[52px] w-full items-center gap-3.5 rounded-xl px-3 py-2 text-left transition-colors active:bg-gray-100 ${
                action.danger ? "text-red-600" : "text-neutral-text"
              }`}
            >
              <Icon
                name={action.icon}
                className={`text-[22px] ${
                  action.danger ? "text-red-500" : "text-neutral-text-secondary"
                }`}
              />
              <span className="flex min-w-0 flex-col">
                <span className="text-base font-medium">{action.label}</span>
                {action.hint ? (
                  <span className="text-xs text-neutral-text-secondary">{action.hint}</span>
                ) : null}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </BottomSheet>
  );
}
