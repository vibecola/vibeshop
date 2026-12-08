"use client";

import {
  badgeFor,
  formatDate,
  formatDuration,
  type VideoDoc,
} from "@/lib/videos";
import { buildVideoActions, type VideoHandlers } from "./actions";
import { VideoPoster } from "./VideoPoster";

/**
 * Плитка ролика.
 *
 * **Обложка не обрезается** — как она устроена и почему, написано в
 * `VideoPoster`: то же решение действует в очереди модерации, и живёт оно в
 * одном файле на обе плитки.
 *
 * **Плашка одна.** Раньше их было две — стадия транскода и состояние
 * публикации, — и на готовом ролике они повторяли друг друга: «Готово» рядом с
 * «На модерации». Плашка отвечает на единственный вопрос, который есть у
 * автора: видно ли ролик людям, и если нет, то чего он ждёт.
 *
 * **Действия на телефоне спрятаны за «ещё», на широком экране стоят рядом.** В
 * колонке шириной в половину телефона четыре кнопки с подписями не помещаются,
 * а на широком экране прятать их значит добавить нажатие на ровном месте.
 * Набор при этом один и тот же — он собран в `buildVideoActions`.
 */

type Props = {
  video: VideoDoc;
  handlers: VideoHandlers;
  /** Открыть шторку действий — на телефоне и по нажатию на необработанный ролик. */
  onMore: (video: VideoDoc) => void;
};

export function VideoCard({ video, handlers, onMore }: Props) {
  const badge = badgeFor(video);
  const ready = video.status === "ready";
  const title = video.title || "Без названия";
  const duration = formatDuration(video.duration_seconds);
  const actions = buildVideoActions(video, handlers);

  return (
    <article className="flex flex-col overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm transition-shadow duration-base ease-out md:hover:shadow-md">
      <button
        type="button"
        onClick={() => (ready ? handlers.onPlay(video) : onMore(video))}
        aria-label={ready ? `Смотреть «${title}»` : `Действия с «${title}»`}
        className="group relative block aspect-[4/5] w-full overflow-hidden bg-neutral-900 md:aspect-[4/3]"
      >
        <VideoPoster url={video.poster_url} />

        {ready ? (
          <span className="absolute inset-0 flex items-center justify-center transition-colors duration-base group-hover:bg-black/25">
            <span className="flex size-12 items-center justify-center rounded-full bg-white/90 text-neutral-text shadow-lg transition-opacity duration-base md:size-14 md:opacity-0 md:group-hover:opacity-100">
              <span className="material-symbols-outlined text-[26px] md:text-[28px]">
                play_arrow
              </span>
            </span>
          </span>
        ) : (
          <span className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent px-2.5 pb-2.5 pt-6 text-left">
            <span className="block text-[11px] font-semibold leading-snug text-white md:text-xs">
              {video.status === "failed"
                ? video.error_message || "Не удалось обработать"
                : video.status === null
                  ? "Состояние неизвестно: нужен реиндекс поиска"
                  : "Идёт обработка"}
            </span>
            {/* Полоса только в processing: в queued воркер ещё не взял задачу, и
                «0%» читалось бы как зависшая обработка. */}
            {video.status === "processing" && video.progress_percent !== null ? (
              <span className="mt-1.5 block h-1.5 w-full overflow-hidden rounded-full bg-white/25">
                <span
                  className="block h-full rounded-full bg-white transition-[width] duration-slow"
                  style={{ width: `${video.progress_percent}%` }}
                />
              </span>
            ) : null}
          </span>
        )}

        {duration && ready ? (
          <span className="absolute right-1.5 top-1.5 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] font-bold tabular-nums text-white">
            {duration}
          </span>
        ) : null}
      </button>

      <div className="flex flex-1 flex-col gap-1.5 p-2.5 md:gap-2 md:p-4">
        <span
          className={`inline-flex w-fit items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold ${badge.tone}`}
        >
          <span className="material-symbols-outlined text-[13px]">{badge.icon}</span>
          {badge.label}
        </span>

        <h3
          title={title}
          className="line-clamp-2 text-[13px] font-bold leading-[17px] text-neutral-text md:text-[15px] md:leading-5"
        >
          {title}
        </h3>
        <p className="text-[11px] text-neutral-text-secondary md:text-xs">
          {formatDate(video.created_at)}
        </p>

        <div className="mt-auto pt-1.5">
          {/* Телефон: одна кнопка «ещё». Широкий экран: тот же набор рядом. */}
          <button
            type="button"
            onClick={() => onMore(video)}
            className="flex h-9 w-full items-center justify-center gap-1.5 rounded-lg bg-[#f0f2f4] text-xs font-bold text-neutral-text-secondary transition-colors hover:bg-gray-200 md:hidden"
          >
            <span className="material-symbols-outlined text-base">more_horiz</span>
            Действия
          </button>

          {/* Ряд переносится: у админа действий пять, и в карточке шириной
              ~225px они не помещались — «Удалить» уезжала под обрез карточки. */}
          <div className="hidden flex-wrap items-center gap-1.5 md:flex">
            {!ready ? (
              <span className="flex h-9 flex-1 items-center justify-center gap-1.5 rounded-lg border border-gray-200 px-3 text-xs font-bold text-gray-400">
                <span className="material-symbols-outlined text-base">
                  hourglass_empty
                </span>
                Показ недоступен
              </span>
            ) : null}
            {actions
              .filter((action) => action.key !== "play")
              .map((action) => (
                <button
                  key={action.key}
                  type="button"
                  onClick={action.run}
                  title={action.label}
                  aria-label={action.label}
                  className={`flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg border px-2.5 text-xs font-bold transition-colors ${
                    action.primary
                      ? "flex-1 border-transparent bg-primary px-3 text-white hover:bg-primary-dark"
                      : action.danger
                        ? "border-gray-200 text-red-500 hover:bg-red-50"
                        : "border-gray-200 text-neutral-text-secondary hover:bg-gray-50"
                  }`}
                >
                  <span className="material-symbols-outlined text-base">
                    {action.icon}
                  </span>
                  {/* Подпись у главного действия и у выключателя показа:
                      остальные узнаются по значку и подсказке, а эти два
                      меняют состояние ролика и обязаны называться словами. */}
                  {action.primary || action.key === "hide" ? (
                    <span>{action.label}</span>
                  ) : null}
                </button>
              ))}
          </div>
        </div>
      </div>
    </article>
  );
}
