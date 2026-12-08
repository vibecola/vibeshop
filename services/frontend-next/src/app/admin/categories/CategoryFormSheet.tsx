"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { CategorySelect } from "@/components/admin/CategorySelect";
import { UploadOverlay } from "@/components/admin/UploadOverlay";
import { usePendingUpload } from "@/components/cabinet/usePendingUpload";
import {
  CATEGORY_ICON_MAX,
  CATEGORY_IMAGE_MAX_BYTES,
  CATEGORY_IMAGE_TYPES,
  CATEGORY_NAME_MAX,
  childrenOf,
  uploadCategoryImageFile,
  type AdminCategory,
  type CategoryImageFile,
  type CategoryInput,
  type CategorySuggestion,
} from "@/lib/admin-categories";

import { NameHolderNotice } from "./NameHolderNotice";

/**
 * Форма категории: создание и правка одной шторкой.
 *
 * Поверхность общая (`components/cabinet/BottomSheet`), как у всех вопросов в
 * кабинете и админке. Своё окно посреди экрана повторяло бы её приметы руками и
 * всё равно разошлось бы: замка прокрутки под собой у него не было, а жестом
 * оно не утягивалось.
 *
 * Два отличия от оригинала, оба про обещания формы:
 *
 * * **Название принимает 255 символов.** Поле в Jinja стояло с `maxlength="100"`
 *   при `max_length=255` на сервере и запрещало половину допустимых имён.
 *   Соседнее поле в «Создать и перенаправить» при этом стояло с 255.
 * * **Порядок сортировки при создании больше не выбрасывается.** Оригинал
 *   показывал поле, давал его заполнить и отправлял вместо него `max+1` по
 *   братьям. Пустое поле по-прежнему означает «в конец», но набранное число
 *   теперь доезжает.
 *
 * Картинка проверяется до отправки по тем же пределам, что стоят в
 * `app/services/categories.py`: десять мегабайт и пять форматов. Иначе человек
 * ждёт заливки, чтобы получить отказ на английском.
 *
 * Выбранный файл уезжает на сервер сразу (`usePendingUpload`), а в категорию
 * ставится только по «Сохранить»: форма отдаёт наверх адреса уже загруженного
 * файла. Пока файл едет, «Сохранить» ждёт его; не доехал — форма не уходит.
 */

export type ImageIntent =
  | { kind: "keep" }
  | { kind: "replace"; image: CategoryImageFile }
  | { kind: "remove" };

type Props = {
  open: boolean;
  categories: AdminCategory[];
  /** Ожидающие предложения: они держат имена, которых в дереве не видно. */
  suggestions: CategorySuggestion[];
  /** `null` — создаём новую категорию. */
  editing: AdminCategory | null;
  /** Родитель для новой категории: приезжает из кнопки «+» на строке дерева. */
  defaultParentId: number | null;
  saving: boolean;
  error: string;
  onClose: () => void;
  onSubmit: (input: CategoryInput, image: ImageIntent) => void;
  onDelete: () => void;
};

export function CategoryFormSheet({
  open,
  categories,
  suggestions,
  editing,
  defaultParentId,
  saving,
  error,
  onClose,
  onSubmit,
  onDelete,
}: Props) {
  const [name, setName] = useState("");
  const [parentId, setParentId] = useState<number | null>(null);
  const [sort, setSort] = useState("");
  const [icon, setIcon] = useState("");
  const [image, setImage] = useState<ImageIntent["kind"]>("keep");
  const upload = usePendingUpload(uploadCategoryImageFile);
  const resetUpload = upload.reset;
  const [waiting, setWaiting] = useState(false);
  const [preview, setPreview] = useState<string | null>(null);
  const [localError, setLocalError] = useState("");
  const [session, setSession] = useState(0);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setName(editing?.name ?? "");
    setParentId(editing ? editing.parent_id : defaultParentId);
    setSort(editing ? String(editing.sort_order) : "");
    setIcon(editing?.icon ?? "");
    setImage("keep");
    resetUpload();
    setWaiting(false);
    setPreview(editing?.image_url ?? null);
    setLocalError("");
    setSession((n) => n + 1);
  }, [open, editing, defaultParentId, resetUpload]);

  // Ссылка на выбранный файл живёт, пока её показывают: не отпустив её, вкладка
  // держит файл в памяти до перезагрузки.
  useEffect(() => {
    if (image !== "replace" || !preview?.startsWith("blob:")) return undefined;
    const url = preview;
    return () => URL.revokeObjectURL(url);
  }, [image, preview]);

  function pickFile(file: File | undefined) {
    if (!file) return;
    if (!CATEGORY_IMAGE_TYPES.includes(file.type)) {
      setLocalError("Подойдёт PNG, JPEG, GIF или WEBP.");
      return;
    }
    if (file.size > CATEGORY_IMAGE_MAX_BYTES) {
      setLocalError("Файл больше 10 МБ. Возьмите меньше.");
      return;
    }
    setLocalError("");
    setImage("replace");
    setPreview(URL.createObjectURL(file));
    upload.start(file);
  }

  async function submit() {
    const trimmed = name.trim();
    if (!trimmed) {
      setLocalError("Введите название категории.");
      return;
    }
    setLocalError("");

    let intent: ImageIntent = { kind: image === "replace" ? "keep" : image };
    if (image === "replace") {
      setWaiting(true);
      const uploaded = await upload.settle();
      setWaiting(false);
      if (!uploaded) {
        setLocalError("Фото не загрузилось. Нажмите «Повторить» или уберите фото.");
        return;
      }
      intent = { kind: "replace", image: uploaded };
    }

    // Пустой порядок означает «в конец списка братьев». Считаем по тем же
    // братьям, что видит дерево, и без выбранной категории: иначе она поехала
    // бы за собственный текущий номер.
    const siblings = childrenOf(categories, parentId).filter((c) => c.id !== editing?.id);
    const typed = Number.parseInt(sort, 10);
    const sortOrder = Number.isNaN(typed)
      ? siblings.reduce((max, c) => Math.max(max, c.sort_order), -1) + 1
      : typed;

    onSubmit(
      {
        name: trimmed,
        parent_id: parentId,
        sort_order: sortOrder,
        icon: icon.trim() || "category",
      },
      intent,
    );
  }

  const shown = localError || error;

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!saving && !waiting}
      title={editing ? "Редактировать категорию" : "Добавить категорию"}
      subtitle={editing ? `id ${editing.id}` : "Появится в каталоге сразу"}
      footer={
        <div className="flex items-center gap-2.5">
          {editing ? (
            <button
              type="button"
              onClick={onDelete}
              disabled={saving}
              className="flex h-12 items-center gap-1.5 rounded-lg px-3 text-[15px] font-bold text-red-600 transition-colors hover:bg-red-50 disabled:opacity-40"
            >
              <span className="material-symbols-outlined text-lg">delete</span>
              Удалить
            </button>
          ) : null}
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="ml-auto h-12 rounded-lg border border-[#d1d5db] bg-white px-5 text-[15px] font-bold text-gray-700 transition-colors hover:bg-gray-50 disabled:opacity-40"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={saving || waiting}
            className="h-12 rounded-lg bg-primary px-6 text-[15px] font-bold text-white transition-colors hover:bg-primary-dark disabled:opacity-40"
          >
            {waiting ? "Ждём фото" : saving ? "Сохраняем" : "Сохранить"}
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-5">
        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary">
            Изображение
          </h3>
          <div className="relative overflow-hidden rounded-xl">
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="relative flex h-40 w-full items-center justify-center overflow-hidden rounded-xl border-2 border-dashed border-gray-200 bg-[#f0f2f4] transition-colors hover:border-primary"
            >
              {preview ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={preview} alt="" className="absolute inset-0 size-full object-cover" />
              ) : (
                <span className="flex flex-col items-center gap-2 text-gray-400">
                  <span className="material-symbols-outlined text-4xl">add_photo_alternate</span>
                  <span className="text-xs font-medium">Нажмите, чтобы загрузить</span>
                </span>
              )}
            </button>
            {image === "replace" ? (
              <UploadOverlay
                status={upload.status}
                error={upload.error}
                onRetry={() => {
                  setLocalError("");
                  upload.retry();
                }}
              />
            ) : null}
          </div>
          <input
            ref={fileRef}
            type="file"
            accept="image/*"
            className="hidden"
            onChange={(event) => {
              pickFile(event.target.files?.[0]);
              event.target.value = "";
            }}
          />
          {preview ? (
            <button
              type="button"
              onClick={() => {
                setImage("remove");
                resetUpload();
                setPreview(null);
              }}
              className="self-start text-xs font-medium text-red-500 transition-colors hover:text-red-700"
            >
              Удалить фото
            </button>
          ) : null}
        </section>

        <section className="flex flex-col gap-1.5">
          <label
            htmlFor="category-name"
            className="text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary"
          >
            Название
          </label>
          <input
            id="category-name"
            type="text"
            value={name}
            maxLength={CATEGORY_NAME_MAX}
            autoFocus
            onChange={(event) => setName(event.target.value)}
            placeholder="Например: Мебель"
            className="h-11 rounded-lg border-none bg-[#f0f2f4] px-4 text-sm text-gray-900 transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
          />
          <span className="self-end text-xs text-gray-400 tabular-nums">
            {name.length} из {CATEGORY_NAME_MAX}
          </span>
          <NameHolderNotice
            name={name}
            categories={categories}
            suggestions={suggestions}
            ignoreIds={editing ? [editing.id] : []}
          />
        </section>

        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary">
            Размещение
          </h3>
          <CategorySelect
            key={session}
            categories={categories}
            value={parentId}
            onChange={setParentId}
            excludeId={editing?.id ?? null}
            targetHint={editing ? "Будет лежать в" : "Будет создана в"}
          />
        </section>

        <section className="flex flex-col gap-1.5">
          <label
            htmlFor="category-sort"
            className="text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary"
          >
            Порядок сортировки
          </label>
          <input
            id="category-sort"
            type="number"
            min={0}
            value={sort}
            onChange={(event) => setSort(event.target.value)}
            placeholder="Пусто: встанет последней"
            className="h-11 rounded-lg border-none bg-[#f0f2f4] px-4 text-sm text-gray-900 transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
          />
        </section>

        <section className="flex flex-col gap-1.5">
          <label
            htmlFor="category-icon"
            className="text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary"
          >
            Значок
          </label>
          <div className="flex items-center gap-3">
            <span className="flex size-12 shrink-0 items-center justify-center rounded-xl bg-primary/10">
              <span className="material-symbols-outlined text-[28px] text-primary">
                {icon.trim() || "category"}
              </span>
            </span>
            <input
              id="category-icon"
              type="text"
              value={icon}
              maxLength={CATEGORY_ICON_MAX}
              onChange={(event) => setIcon(event.target.value)}
              placeholder="category"
              className="h-11 flex-1 rounded-lg border-none bg-[#f0f2f4] px-4 font-mono text-sm text-gray-900 transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
            />
          </div>
          <p className="text-xs text-neutral-text-secondary">
            Имя значка из набора Material Symbols. Образец слева обновляется сразу.
          </p>
        </section>

        {shown ? (
          <p className="flex items-start gap-1.5 rounded-lg bg-red-50 px-3 py-2.5 text-sm text-red-600">
            <span className="material-symbols-outlined shrink-0 text-base">error</span>
            {shown}
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}
