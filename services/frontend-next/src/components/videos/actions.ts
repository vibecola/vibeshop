import { publicationState, type VideoDoc } from "@/lib/videos";

/**
 * Что можно сделать с роликом — один список на два способа его показать.
 *
 * На широком экране это ряд кнопок под плиткой, на телефоне — список в шторке
 * из-под «ещё». Разметка разная по необходимости: в колонке шириной в половину
 * телефона четыре кнопки с подписями не стоят, а прятать действия за «ещё» на
 * экране, где места вдоволь, значит добавить лишнее нажатие. Но набор, порядок
 * и условия доступности обязаны быть одни, иначе на телефоне однажды не
 * окажется действия, которое есть на компьютере, — поэтому они собраны здесь,
 * а не в разметке каждого из двух мест.
 */
export type VideoAction = {
  key: string;
  label: string;
  icon: string;
  /** Необратимое: красная строка в шторке и красная кнопка в ряду. */
  danger?: boolean;
  /** Главное действие карточки: единственное, что подсвечено цветом. */
  primary?: boolean;
  run: () => void;
};

export type VideoHandlers = {
  onPlay: (video: VideoDoc) => void;
  onToggleActive: (video: VideoDoc, next: boolean) => void;
  onShare: (video: VideoDoc) => void;
  onEdit: (video: VideoDoc) => void;
  onDelete: (video: VideoDoc) => void;
  /**
   * Выпустить ролик в ленту. Появляется только там, где автор сам себе
   * модератор (`selfModerated` в области раздела): ручка `/verify` закрыта
   * проверкой роли, и в кабинете такая кнопка вернула бы 403.
   */
  onPublish?: (video: VideoDoc) => void;
  /** Передать ролик другому автору. Есть только в разделе редакции. */
  onTransfer?: (video: VideoDoc) => void;
};

export function buildVideoActions(
  video: VideoDoc,
  handlers: VideoHandlers,
): VideoAction[] {
  const ready = video.status === "ready";
  const actions: VideoAction[] = [];

  if (ready) {
    actions.push({
      key: "play",
      label: "Смотреть",
      icon: "play_arrow",
      run: () => handlers.onPlay(video),
    });
  }

  // Публикацией автор не распоряжается, только показом: `is_verified` ставит
  // модератор, и ручка /verify закрыта проверкой роли. Кнопки «Опубликовать» в
  // кабинете нет не для красоты, её нажатие вернуло бы 403.
  //
  // Там, где автор сам себе модератор (редакция), обе роли сходятся в одной
  // кнопке: «Опубликовать» поднимает оба флага, «Скрыть» снимает `is_active`.
  // Отдельная пара «Показывать / Скрыть» рядом с ней означала бы два разных
  // ответа на вопрос «видно ли ролик людям».
  if (ready) {
    const published = publicationState(video) === "published";
    const publish = handlers.onPublish;
    if (publish && !published) {
      actions.push({
        key: "publish",
        label: "Опубликовать",
        icon: "publish",
        primary: true,
        run: () => publish(video),
      });
    } else {
      actions.push(
        video.is_active
          ? {
              key: "hide",
              label: "Скрыть",
              icon: "visibility_off",
              run: () => handlers.onToggleActive(video, false),
            }
          : {
              key: "show",
              label: "Показывать",
              icon: "visibility",
              primary: true,
              run: () => handlers.onToggleActive(video, true),
            },
      );
    }
  }

  // Ссылкой делимся только когда по ней действительно что-то откроется: до
  // модерации ролик публично не отдаётся, и такая ссылка вернула бы 404 тому,
  // кому её отправили.
  if (publicationState(video) === "published" && video.share_url) {
    actions.push({
      key: "share",
      label: "Скопировать ссылку",
      icon: "link",
      run: () => handlers.onShare(video),
    });
  }

  actions.push({
    key: "edit",
    label: "Изменить название",
    icon: "edit",
    run: () => handlers.onEdit(video),
  });

  // Владение роликом — это пара (author_type, author_id), поэтому после
  // передачи ролик уходит из этого списка и появляется у получателя.
  const transfer = handlers.onTransfer;
  if (transfer) {
    actions.push({
      key: "transfer",
      label: "Передать автору",
      icon: "assignment_ind",
      run: () => transfer(video),
    });
  }

  actions.push({
    key: "delete",
    label: "Удалить",
    icon: "delete",
    danger: true,
    run: () => handlers.onDelete(video),
  });

  return actions;
}
