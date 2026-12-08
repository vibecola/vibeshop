"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { updateVideo, type VideoDoc } from "@/lib/videos";

/**
 * Правка названия и описания. Одна форма на две роли: автор правит своё, а
 * модератор чужое, и различаются они ручкой сохранения и подписью автора над
 * полями (`persist` и `note`).
 *
 * Из карточки автору доступен только текст: `is_verified` ставит модератор, а
 * `is_active` переключается одним нажатием прямо в списке — форма ради тумблера
 * добавляла бы шаг «сохранить» к действию, которое и так мгновенное.
 *
 * **Шторка не размонтируется на закрытии и держит последний ролик.** Уходит она
 * вниз переходом, и на это время содержимое должно остаться на месте: без этого
 * из-под пальца уезжала бы пустая рамка. По той же причине поля живут
 * состоянием, а не читаются из пропа на каждый рендер — фоновый опрос списка
 * идёт и при открытой шторке, и пришедший ответ иначе затирал бы то, что
 * человек печатает.
 */

type Props = {
  video: VideoDoc | null;
  onClose: () => void;
  /** Написать новое значение в уже показанную карточку, не дожидаясь индекса. */
  onSaved: (
    id: number,
    patch: { title: string | null; description: string | null },
  ) => void;
  /**
   * Чем сохранять. По умолчанию авторская ручка `/me/{id}`: она проверяет
   * владение и для чужого ролика вернула бы 403. Очередь модерации правит
   * чужие карточки и подставляет сюда админский путь. Форма при этом одна:
   * поля, ограничения и поведение шторки у обеих ролей совпадают, а вторая её
   * копия разошлась бы с первой на первой же правке.
   */
  persist?: (
    id: number,
    patch: { title: string | null; description: string | null },
  ) => Promise<void>;
  /**
   * Строка над полями. У модератора там автор: правится чужой текст, и подпись
   * должна быть перед глазами, иначе легко переписать карточку, приняв её за
   * свою.
   */
  note?: string;
};

export function EditSheet({ video, onClose, onSaved, persist, note }: Props) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Последний ролик, который здесь правили: пока шторка уезжает вниз, в пропе
  // уже `null`, а на экране она ещё видна.
  const shown = useRef<VideoDoc | null>(null);
  if (video) shown.current = video;
  const current = video ?? shown.current;

  // Поля заполняются на каждое НОВОЕ открытие, а не на каждый рендер: иначе
  // ответ фонового опроса возвращал бы в поле сохранённое значение поверх
  // набранного.
  useEffect(() => {
    if (!video) return;
    setTitle(video.title ?? "");
    setDescription(video.description ?? "");
    setError(null);
  }, [video]);

  async function save() {
    if (!current) return;
    setSaving(true);
    setError(null);
    const patch = {
      title: title.trim() || null,
      description: description.trim() || null,
    };
    try {
      await (persist ?? updateVideo)(current.id, patch);
      onSaved(current.id, patch);
      onClose();
    } catch (saveError) {
      setError(
        saveError instanceof Error && saveError.message
          ? saveError.message
          : "Не удалось сохранить",
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <BottomSheet
      open={video !== null}
      onClose={onClose}
      dismissible={!saving}
      title="Название и описание"
      subtitle={current?.title || undefined}
      footer={
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-12 flex-1 items-center justify-center rounded-xl border border-gray-200 px-4 text-[15px] font-bold text-neutral-text-secondary transition-colors hover:bg-gray-50 md:h-10 md:flex-none md:text-sm"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={save}
            disabled={saving}
            className="inline-flex h-12 flex-1 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:pointer-events-none disabled:opacity-50 md:ml-auto md:h-10 md:flex-none md:text-sm"
          >
            <span className="material-symbols-outlined text-xl">save</span>
            Сохранить
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        {note ? (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800">
            {note}
          </p>
        ) : null}

        <label className="flex flex-col gap-2">
          <span className="text-sm font-semibold text-neutral-text">Заголовок</span>
          <input
            type="text"
            maxLength={200}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            className="h-12 w-full rounded-xl border border-gray-200 bg-white px-4 text-sm text-neutral-text outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/20"
          />
        </label>

        <label className="flex flex-col gap-2">
          <span className="text-sm font-semibold text-neutral-text">Описание</span>
          <textarea
            rows={4}
            maxLength={2000}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            className="w-full resize-y rounded-xl border border-gray-200 bg-white px-4 py-3 text-sm leading-5 text-neutral-text outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/20"
          />
        </label>

        {error ? (
          <p role="alert" className="text-sm font-medium text-red-600">
            {error}
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}
