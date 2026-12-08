import type { IconName } from "@/components/icons/Icon";
import { isSyncing, type FeedSource } from "@/lib/catalog-feeds";
import type { ImportScope } from "@/lib/catalog-import-scope";

/**
 * Что можно сделать с источником — один список на два способа его показать.
 *
 * На широком экране это ряд кнопок-иконок в строке источника, на телефоне —
 * список в шторке из-под «ещё». Разметка разная по необходимости: четыре
 * квадратные кнопки рядом с названием на 360px переносятся на вторую строку и
 * стоят там без подписей, то есть человек выбирает действие по картинке. Но
 * набор и условия доступности обязаны быть одни, иначе на телефоне однажды не
 * окажется действия, которое есть на компьютере, — поэтому они собраны здесь,
 * а не в разметке каждого из двух мест.
 *
 * «Синхронизировать» в список не входит: это главное действие строки, оно
 * стоит отдельной кнопкой на обоих экранах и в шторку не прячется.
 */
export type SourceAction = {
  key: string;
  label: string;
  icon: IconName;
  /** Необратимое: красная строка в шторке и красная кнопка в ряду. */
  danger?: boolean;
  run: () => void;
};

export type SourceHandlers = {
  onEdit: (feed: FeedSource) => void;
  onRules: (feed: FeedSource) => void;
  onDelete: (feed: FeedSource) => void;
};

export function buildSourceActions(
  feed: FeedSource,
  scope: ImportScope,
  handlers: SourceHandlers,
): SourceAction[] {
  const actions: SourceAction[] = [
    {
      key: "edit",
      label: "Настроить",
      icon: "tune",
      run: () => handlers.onEdit(feed),
    },
  ];

  // Правила ставит админ: ручки подбора и записи админские, компании они
  // отвечают 403. Кнопка, которой нельзя воспользоваться, хуже её отсутствия.
  if (scope.canSetFeedRules) {
    actions.push({
      key: "rules",
      label: "Правила разбора",
      icon: "rule",
      run: () => handlers.onRules(feed),
    });
  }

  actions.push({
    key: "delete",
    label: "Удалить источник",
    icon: "delete",
    danger: true,
    run: () => handlers.onDelete(feed),
  });

  return actions;
}

/** Синхронизация возможна: она не идёт прямо сейчас. */
export function canSyncNow(feed: FeedSource): boolean {
  return !isSyncing(feed);
}
