"use client";

import { SelectCheck } from "@/components/cabinet/SelectionBar";
import { VideoPoster } from "@/components/videos/VideoPoster";
import {
  authorName,
  badgeForModerator,
  AUTHOR_LABELS,
  type ModerationVideo,
} from "@/lib/admin-video-moderation";
import { formatDate, formatDuration } from "@/lib/videos";

/**
 * Карточка очереди: ролик, его автор и решение.
 *
 * От плитки кабинета отличается тем, ради чего этот экран и существует: здесь
 * видно, чей это ролик, и здесь стоит решение о публикации. Автор поднят над
 * названием намеренно: модератор смотрит на чужое, и «чьё» он спрашивает
 * раньше, чем «про что».
 *
 * Кнопка решения есть только у готовых роликов: одобрять нечего, пока
 * транскод не закончился, и в ленту такой ролик всё равно не попадёт.
 *
 * Обложка не обрезается: то же правило и тот же `VideoPoster`, что в ленте
 * кабинета. Один ролик в двух списках обязан выглядеть одинаково.
 */

type Props = {
  video: ModerationVideo;
  onPlay: (video: ModerationVideo) => void;
  onDecide: (video: ModerationVideo, approve: boolean) => void;
  /** Галочка выбора для массового одобрения: только у готовых роликов очереди. */
  selectable?: boolean;
  selected?: boolean;
  onToggleSelect?: () => void;
  onEdit: (video: ModerationVideo) => void;
  onDelete: (video: ModerationVideo) => void;
};

export function ModerationCard({
  video,
  onPlay,
  onDecide,
  onEdit,
  onDelete,
  selectable = false,
  selected = false,
  onToggleSelect,
}: Props) {
  const badge = badgeForModerator(video);
  const ready = video.status === "ready";
  const title = video.title || "Без названия";
  const duration = formatDuration(video.duration_seconds);
  const author = authorName(video);
  const role = video.author_type ? AUTHOR_LABELS[video.author_type] : null;

  return (
    <article
      className={`flex flex-col overflow-hidden rounded-xl border bg-white shadow-sm transition-shadow duration-base ease-out hover:shadow-md ${
        selected ? "border-primary ring-2 ring-primary" : "border-gray-100"
      }`}
    >
      <div className="relative aspect-video w-full overflow-hidden bg-neutral-900">
        <VideoPoster url={video.poster_url} />
        {selectable && ready ? (
          <SelectCheck
            checked={selected}
            label={selected ? `Снять выбор: ${title}` : `Выбрать: ${title}`}
            onChange={() => onToggleSelect?.()}
            className="absolute left-0 top-0 z-20"
          />
        ) : null}

        {ready ? (
          <button
            type="button"
            onClick={() => onPlay(video)}
            aria-label={`Смотреть «${title}»`}
            className="group absolute inset-0 flex items-center justify-center transition-colors duration-base hover:bg-black/25"
          >
            {/* На тач-устройстве наведения нет, и кружок «смотреть» был бы
                невидим: там он стоит всегда, полупрозрачным. */}
            <span className="flex size-14 items-center justify-center rounded-full bg-white/90 text-neutral-text opacity-70 shadow-lg transition-opacity duration-base group-hover:opacity-100 [@media(hover:hover)]:opacity-0">
              <span className="material-symbols-outlined text-[28px]">play_arrow</span>
            </span>
          </button>
        ) : (
          <span className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent px-3 pb-3 pt-6">
            <span className="block text-xs font-semibold leading-snug text-white">
              {video.status === "failed"
                ? video.error_message || "Не удалось обработать"
                : video.status === null
                  ? "Состояние неизвестно: нужен реиндекс поиска"
                  : "Идёт обработка"}
            </span>
          </span>
        )}

        {duration && ready ? (
          <span className="absolute right-2 top-2 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] font-bold tabular-nums text-white">
            {duration}
          </span>
        ) : null}
      </div>

      <div className="flex flex-1 flex-col gap-2 p-4">
        <span
          className={`inline-flex w-fit items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold ${badge.tone}`}
        >
          <span className="material-symbols-outlined text-[13px]">{badge.icon}</span>
          {badge.label}
        </span>

        <div className="flex min-w-0 items-center gap-2">
          {video.author_avatar_url ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={video.author_avatar_url}
              alt=""
              loading="lazy"
              className="size-6 shrink-0 rounded-full object-cover"
            />
          ) : (
            <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-[#f0f2f4] text-gray-400">
              <span className="material-symbols-outlined text-[14px]">person</span>
            </span>
          )}
          <span
            title={author}
            className="truncate text-xs font-semibold text-neutral-text"
          >
            {author}
          </span>
          {role ? (
            <span className="shrink-0 rounded bg-[#f0f2f4] px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-neutral-text-secondary">
              {role}
            </span>
          ) : null}
        </div>

        <div>
          <h3 title={title} className="truncate text-[15px] font-bold text-neutral-text">
            {title}
          </h3>
          {video.description ? (
            <p className="mt-0.5 line-clamp-2 text-xs leading-4 text-neutral-text-secondary">
              {video.description}
            </p>
          ) : null}
          <p className="mt-1 text-xs text-neutral-text-secondary">
            {formatDate(video.created_at)}
          </p>
        </div>

        {/* На широком экране ряд переносится, а у главной кнопки есть нижняя
            ширина: при двух колонках рядом с боковым меню карточка ~190px, и
            «Удалить» выталкивало за её обрез. Телефон не трогаем — там подпись
            главной кнопки переносится на вторую строку. */}
        <div className="mt-auto flex flex-wrap items-center gap-1.5 pt-2">
          {!ready ? (
            <span className="flex h-9 flex-1 items-center justify-center gap-1.5 rounded-lg border border-gray-200 px-3 text-xs font-bold text-gray-400">
              <span className="material-symbols-outlined text-base">hourglass_empty</span>
              Ещё не готово
            </span>
          ) : video.is_verified ? (
            <button
              type="button"
              onClick={() => onDecide(video, false)}
              className="flex h-11 flex-1 md:min-w-[8.5rem] items-center justify-center gap-1.5 rounded-lg border border-gray-200 px-3 text-xs font-bold text-neutral-text-secondary transition-colors hover:bg-gray-50 md:h-9"
            >
              <span className="material-symbols-outlined text-base">block</span>
              Снять с публикации
            </button>
          ) : (
            <button
              type="button"
              onClick={() => onDecide(video, true)}
              className="flex h-11 flex-1 md:min-w-[8.5rem] items-center justify-center gap-1.5 rounded-lg bg-primary px-3 text-xs font-bold text-white transition-colors hover:bg-primary-dark md:h-9"
            >
              <span className="material-symbols-outlined text-base">check</span>
              Одобрить
            </button>
          )}

          <button
            type="button"
            onClick={() => onEdit(video)}
            title="Изменить название и описание"
            aria-label="Изменить название и описание"
            className="flex size-11 shrink-0 items-center justify-center rounded-lg border border-gray-200 text-neutral-text-secondary transition-colors hover:bg-gray-50 md:size-9"
          >
            <span className="material-symbols-outlined text-lg">edit</span>
          </button>
          <button
            type="button"
            onClick={() => onDelete(video)}
            title="Удалить безвозвратно"
            aria-label="Удалить безвозвратно"
            className="ml-2 flex size-11 shrink-0 items-center justify-center rounded-lg border border-gray-200 text-red-500 transition-colors hover:border-red-200 hover:bg-red-50 md:size-9"
          >
            <span className="material-symbols-outlined text-lg">delete</span>
          </button>
        </div>
      </div>
    </article>
  );
}
