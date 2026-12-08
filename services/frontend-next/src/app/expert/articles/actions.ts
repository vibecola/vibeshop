import type { IconName } from "@/components/icons";
import type { ArticleDoc } from "@/lib/articles";
import type { ArticlesScope } from "@/lib/articles-scope";

/**
 * Что можно сделать со статьёй — один список на все места, откуда её трогают.
 *
 * Сейчас место одно, шторка из-под «⋯» в строке списка. Список всё равно
 * собран отдельно от разметки: у роликов ровно эта развилка уже случилась
 * (`components/videos/actions.ts`), и там два места успели разойтись: на телефоне
 * не оказалось действия, которое было на компьютере. Заводить вторую копию,
 * когда появится ряд кнопок на широком экране, будет некуда.
 *
 * Порядок здесь — порядок на экране: правка первой, необратимое последним.
 */

export type ArticleAction = {
  key: string;
  label: string;
  /** Строка под подписью: чем действие обернётся. */
  hint?: string;
  icon: IconName;
  /** Необратимое: красная строка. */
  danger?: boolean;
  run: () => void;
};

export type ArticleHandlers = {
  onEdit: (article: ArticleDoc) => void;
  onOpen: (article: ArticleDoc) => void;
  onShare: (article: ArticleDoc) => void;
  onUnpublish: (article: ArticleDoc) => void;
  onDelete: (article: ArticleDoc) => void;
  /** Передача владения. Зовётся только там, где область её разрешила. */
  onTransfer: (article: ArticleDoc) => void;
};

export function buildArticleActions(
  scope: ArticlesScope,
  article: ArticleDoc,
  handlers: ArticleHandlers,
): ArticleAction[] {
  const published = article.is_published === true;
  const actions: ArticleAction[] = [
    {
      key: "edit",
      label: "Редактировать",
      icon: "edit",
      run: () => handlers.onEdit(article),
    },
  ];

  // Читателю статью показываем и ссылкой делимся только когда по ней
  // действительно что-то откроется: черновик публично не отдаётся, и такая
  // ссылка вернула бы 404 тому, кому её отправили.
  if (published) {
    actions.push(
      {
        key: "open",
        label: "Посмотреть как читатель",
        icon: "visibility",
        run: () => handlers.onOpen(article),
      },
      {
        key: "share",
        label: "Поделиться ссылкой",
        icon: "link",
        run: () => handlers.onShare(article),
      },
      {
        key: "unpublish",
        label: "Снять с публикации",
        hint: "Статья станет черновиком, ссылка перестанет открываться",
        icon: "visibility_off",
        run: () => handlers.onUnpublish(article),
      },
    );
  }

  // Передача владения. У кабинета такой ручки нет вовсе: своя статья и так
  // своя. Переданная статья перестаёт быть статьёй Благоустрой насовсем,
  // поэтому строка стоит рядом с необратимым, но красной не становится: автор
  // её получит, а не потеряет. Статья специалиста уже принадлежит ему, и
  // сервер её передать не даст.
  if (scope.canTransfer && article.created_by_admin === true) {
    actions.push({
      key: "transfer",
      label: "Передать эксперту",
      hint: "Он станет автором и будет править статью в своём кабинете",
      icon: "assignment_ind",
      run: () => handlers.onTransfer(article),
    });
  }

  actions.push({
    key: "delete",
    label: "Удалить статью",
    icon: "delete",
    danger: true,
    run: () => handlers.onDelete(article),
  });

  return actions;
}
