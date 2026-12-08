"use client";

import { useRef, useState } from "react";

import { UploadFailed, UploadSpinner } from "@/components/cabinet/UploadStatus";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { AVATAR_ACCEPT, validateAvatar } from "@/lib/expert-profile";

import { AvatarCropSheet } from "./AvatarCropSheet";
import type { ExpertProfileController } from "./useExpertProfile";

/**
 * Портрет специалиста: плитка, выбор файла и обрезка.
 *
 * На телефоне это строка — круг, подпись и кнопка «Удалить» рядом, — а не
 * квадрат с зоной «перетащите файл». Перетаскивать на телефоне неоткуда, и
 * сотня пикселей под эту надпись стоит двух полей формы, которых не видно;
 * наведения с подписью «Изменить фото» там тоже не бывает, поэтому вход в
 * выбор файла — значок камеры на углу круга, видимый всегда. Выше md
 * возвращается прежний крупный круг с наведением и перетаскиванием. Ровно тот
 * же вывод, к которому пришли логотип компании и сетка фотографий товара.
 *
 * Удаление откладывается до «Сохранить» и при этом сразу снимает публикацию:
 * без портрета карточка из поиска пропадает, и узнать об этом после
 * сохранения — значит узнать слишком поздно. Отменить удаление можно там же,
 * где о нём сказано.
 */

/**
 * Что нужно этому виджету от экрана — восемь полей, а не весь контроллер профиля.
 *
 * Тип структурный намеренно: те же пять полей отдаёт мастер настройки
 * (`/expert/setup`), где карточки на сервере ещё нет вовсе и «удалить» значит
 * «убрать выбранный файл». Второй такой же круг с камерой на углу означал бы
 * второй ответ на вопрос «как здесь выбирают фотографию» — и разошлись бы они
 * на первой правке. `ExpertProfileController` этому типу удовлетворяет, поэтому
 * профиль вызывается ровно как раньше.
 */
export type AvatarPickerTarget = Pick<
  ExpertProfileController,
  | "shownAvatar"
  | "avatarDeleted"
  | "avatarUploading"
  | "avatarUploadError"
  | "retryAvatarUpload"
  | "applyAvatar"
  | "deleteAvatar"
  | "undoDeleteAvatar"
>;

type AvatarPickerProps = {
  profile: AvatarPickerTarget;
  /**
   * `row` — строка формы: круг слева, подпись справа (профиль).
   * `hero` — единственное, что есть на экране: крупный круг по центру, подпись
   * под ним (шаг мастера настройки). На телефоне 80 пикселей в этом шаге
   * читались бы как строка в списке, а строк там нет ни одной.
   */
  layout?: "row" | "hero";
  /** Подпись под кругом. По умолчанию — та, что нужна профилю. */
  hint?: string;
  /** Строка «Фото профиля» над подписью. В `hero` её роль играет заголовок шага. */
  showLabel?: boolean;
};

export function AvatarPicker({
  profile,
  layout = "row",
  hint = "JPG, PNG или WebP, до 5 МБ",
  showLabel = true,
}: AvatarPickerProps) {
  const {
    shownAvatar,
    avatarDeleted,
    avatarUploading,
    avatarUploadError,
    retryAvatarUpload,
    applyAvatar,
    deleteAvatar,
    undoDeleteAvatar,
  } = profile;
  const hero = layout === "hero";
  const toast = useToast();
  const inputRef = useRef<HTMLInputElement>(null);
  const [picked, setPicked] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);

  // Проверка размера стоит до шторки, а не после обрезки: работа над кадром,
  // которую отменяет сообщение об ошибке, — худшее место для этого сообщения.
  function choose(file: File | undefined | null) {
    if (!file) return;
    const error = validateAvatar(file);
    if (error) {
      toast(error, "error");
      return;
    }
    setPicked(file);
  }

  return (
    <div
      className={
        hero
          ? "flex w-full flex-col items-center gap-4"
          : "flex w-full items-center gap-4 md:w-auto md:shrink-0 md:flex-col md:items-center md:gap-3"
      }
    >
      <div className="relative shrink-0">
        <button
          type="button"
          disabled={avatarDeleted}
          onClick={() => inputRef.current?.click()}
          onDragOver={(event) => {
            event.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragOver(false);
            choose(event.dataTransfer.files[0]);
          }}
          aria-label="Изменить фото профиля"
          className={`group relative flex select-none items-center justify-center overflow-hidden rounded-full border bg-[#f0f2f4] transition-colors ${
            hero ? "size-36 md:size-44" : "size-20 md:size-32 lg:size-40"
          } ${
            dragOver ? "border-primary" : "border-gray-200 md:hover:border-primary/40"
          } disabled:cursor-not-allowed`}
        >
          {shownAvatar ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={shownAvatar} alt="Фото профиля" className="size-full object-cover" />
          ) : (
            <Icon
              name="person"
              className={`text-gray-400 ${hero ? "text-[64px] md:text-[76px]" : "text-[40px] md:text-[56px]"}`}
            />
          )}
          <span className="pointer-events-none absolute inset-0 hidden flex-col items-center justify-center gap-1 bg-black/50 opacity-0 transition-opacity duration-base group-hover:opacity-100 md:flex">
            <Icon name="photo_camera" className="text-[26px] text-white" />
            <span className="px-2 text-center text-xs font-medium text-white">Изменить фото</span>
          </span>
          <UploadSpinner active={avatarUploading} />
          {dragOver ? (
            <span className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-full border-4 border-dashed border-primary bg-primary/10">
              <Icon name="cloud_upload" className="text-[30px] text-primary" />
            </span>
          ) : null}
        </button>
        {avatarDeleted ? null : (
          <span
            aria-hidden="true"
            className="absolute bottom-0 right-0 flex size-[30px] items-center justify-center rounded-full border-[2.5px] border-white bg-primary text-white shadow-sm md:hidden"
          >
            <Icon name="photo_camera" className="text-[15px]" />
          </span>
        )}
      </div>

      <input
        ref={inputRef}
        type="file"
        className="hidden"
        accept={AVATAR_ACCEPT}
        onChange={(event) => {
          choose(event.target.files?.[0]);
          // Тот же файл, выбранный дважды подряд, иначе не даёт события
          // `change`: значение поля не изменилось.
          event.target.value = "";
        }}
      />

      <div className={hero ? "w-full text-center" : "min-w-0 flex-1 md:flex-none md:text-center"}>
        {showLabel ? (
          <p className="text-[15px] font-bold text-neutral-text md:hidden">Фото профиля</p>
        ) : null}
        <p className="mt-0.5 text-xs leading-snug text-neutral-text-secondary md:mt-0">{hint}</p>
        <UploadFailed
          error={avatarUploadError}
          onRetry={retryAvatarUpload}
          align={hero ? "center" : "responsive"}
        />

        {avatarDeleted ? (
          <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs leading-snug text-amber-700 md:text-center">
            Будет удалено при сохранении, профиль скроется.
            <button
              type="button"
              onClick={undoDeleteAvatar}
              className="ml-1 font-bold underline md:hover:text-amber-900"
            >
              Отменить
            </button>
          </div>
        ) : shownAvatar ? (
          <div className="mt-2.5 flex flex-wrap gap-2 md:mt-2 md:justify-center">
            {/* Кнопки «Заменить» рядом нет: круг нажимается сам, а значок
                камеры на его углу и есть та кнопка. Вдвоём на 320px они не
                помещались в строку и переносились по одной. */}
            <button
              type="button"
              onClick={deleteAvatar}
              className="flex h-11 items-center rounded-[10px] px-1.5 text-sm font-bold text-red-500 transition-colors md:h-auto md:px-0 md:hover:text-red-700"
            >
              Удалить
            </button>
          </div>
        ) : null}
      </div>

      <AvatarCropSheet
        file={picked}
        onCancel={() => setPicked(null)}
        onApply={(original, thumbnail) => {
          applyAvatar(original, thumbnail);
          setPicked(null);
        }}
      />
    </div>
  );
}
