"use client";

import { useRef } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { badgeFor, formatDate, formatDuration, type VideoDoc } from "@/lib/videos";
import { buildVideoActions, type VideoHandlers } from "./actions";

/**
 * Действия над роликом — то же, что стоит рядом с плиткой на широком экране.
 *
 * Открывается с телефона, где ряд из четырёх кнопок в колонку шириной в
 * половину экрана не помещается. Набор берётся из `buildVideoActions`, а не
 * собирается здесь заново: разойдясь, два места дали бы на телефоне действие,
 * которого нет на компьютере.
 *
 * Шапка повторяет карточку — обложка, название, состояние. Шторка выезжает
 * поверх сетки и закрывает как раз ту плитку, из-под которой её вызвали;
 * без напоминания, о каком ролике речь, «Удалить» становится ставкой.
 */

type Props = {
  video: VideoDoc | null;
  onClose: () => void;
  handlers: VideoHandlers;
};

export function VideoActionsSheet({ video, onClose, handlers }: Props) {
  // Пока шторка уезжает вниз, в пропе уже `null`, а на экране она ещё видна —
  // держим последний ролик, иначе из-под пальца уезжала бы пустая рамка.
  const shown = useRef<VideoDoc | null>(null);
  if (video) shown.current = video;
  const current = video ?? shown.current;

  const actions = current ? buildVideoActions(current, handlers) : [];
  const badge = current ? badgeFor(current) : null;
  const meta = current
    ? [formatDuration(current.duration_seconds), formatDate(current.created_at)]
        .filter(Boolean)
        .join(" · ")
    : "";

  return (
    <BottomSheet
      open={video !== null}
      onClose={onClose}
      title={current?.title || "Без названия"}
      subtitle={meta || undefined}
    >
      {badge ? (
        <span
          className={`mb-3 inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold ${badge.tone}`}
        >
          <span className="material-symbols-outlined text-[13px]">{badge.icon}</span>
          {badge.label}
        </span>
      ) : null}

      <ul className="-mx-1 flex flex-col">
        {actions.map((action) => (
          <li key={action.key}>
            <button
              type="button"
              onClick={() => {
                onClose();
                action.run();
              }}
              className={`flex min-h-[52px] w-full items-center py-2 gap-3 rounded-xl px-3 text-left text-[15px] font-semibold transition-colors active:bg-gray-100 ${
                action.danger ? "text-red-600" : "text-neutral-text"
              }`}
            >
              <span
                className={`material-symbols-outlined text-[22px] ${
                  action.danger ? "text-red-500" : "text-neutral-text-secondary"
                }`}
              >
                {action.icon}
              </span>
              {action.label}
            </button>
          </li>
        ))}
      </ul>
    </BottomSheet>
  );
}
