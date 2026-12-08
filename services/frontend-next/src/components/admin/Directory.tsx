"use client";

import { useId } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { AdminEmpty, AdminError } from "./States";

/**
 * Общая рамка справочника админки: города, сегменты, специализации, комнаты.
 *
 * Четыре экрана отвечают на один вопрос — «что лежит в справочнике и как это
 * поправить», — и до переезда каждый отвечал своими пятьюстами строками. Это
 * видно по расхождениям, которые уже накопились: у городов ошибку валидации
 * разбирают массивом, у специализаций подставляют `[object Object]`; у
 * сегментов есть счётчик символов, у остальных нет; «ничего не найдено» у
 * комнат сбрасывает поиск без фокуса, у городов с фокусом. Ни одно из этих
 * различий никто не выбирал.
 *
 * Здесь вынесено ровно то, что у всех четырёх совпадает по смыслу, а не по
 * виду:
 *
 * - `DirectoryScreen` — четыре состояния экрана (грузим, отказ, пусто, пусто
 *   после поиска) и полоса поиска над ними. Какие состояния возможны, решает не
 *   набор `hidden`-блоков в шаблоне, а два числа: сколько записей всего и
 *   сколько осталось после фильтра;
 * - `DirectoryRow` — строка справочника: значок, название, приписки, правка и
 *   удаление. Комнаты рисуют карточки со снимком и эту строку не берут;
 * - `DirectoryFormSheet` — шторка создания и правки. Кнопка «Удалить» стоит в
 *   ней же и только при правке, как было в оригинале;
 * - `DirectoryField` — подпись, подсказка и счётчик символов у поля.
 *
 * Чего здесь намеренно нет: запросов, знания об адресах ручек и любого «если
 * это города, то...». Область различий у экранов — сами поля формы и текст, и
 * они приезжают детьми, а не флагом.
 */

type ScreenState = "loading" | "ready" | "error";

type EmptyCopy = {
  icon: string;
  title: string;
  text: string;
  action?: React.ReactNode;
};

type DirectoryScreenProps = {
  state: ScreenState;
  /** Что именно не получилось. Пусто — общая формулировка. */
  errorText?: string;
  onRetry: () => void;
  search: string;
  onSearchChange: (value: string) => void;
  searchPlaceholder: string;
  /** Подпись справа от поиска: «12 городов». Пусто — не рисуем. */
  count?: string;
  /** Ряд под поиском: чипсы фильтра по роли. */
  filters?: React.ReactNode;
  /** Строка-подсказка под поиском. */
  hint?: React.ReactNode;
  /** Всего записей в справочнике: ноль означает «пусто», а не «не нашлось». */
  total: number;
  /** Сколько осталось после поиска и фильтров. */
  shown: number;
  /** Сбросить поиск и фильтры: экран «ничего не найдено» предлагает это кнопкой. */
  onResetSearch: () => void;
  empty: EmptyCopy;
  /** Заглушка на время загрузки. По умолчанию строки. */
  skeleton?: React.ReactNode;
  children: React.ReactNode;
};

export function DirectoryScreen({
  state,
  errorText,
  onRetry,
  search,
  onSearchChange,
  searchPlaceholder,
  count,
  filters,
  hint,
  total,
  shown,
  onResetSearch,
  empty,
  skeleton,
  children,
}: DirectoryScreenProps) {
  return (
    <div className="flex flex-col gap-4">
      <div className="rounded-xl border border-neutral-border bg-white p-4 shadow-sm">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
          <label className="relative w-full sm:max-w-sm">
            <span className="sr-only">{searchPlaceholder}</span>
            <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[19px] text-neutral-text-secondary">
              search
            </span>
            <input
              type="search"
              value={search}
              onChange={(event) => onSearchChange(event.target.value)}
              placeholder={searchPlaceholder}
              autoComplete="off"
              className="block h-11 w-full rounded-lg bg-[#f0f2f4] pl-10 pr-3 text-sm text-neutral-text placeholder-neutral-text-secondary transition-colors focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </label>
          {count ? (
            <p className="text-xs text-neutral-text-secondary sm:ml-auto" aria-live="polite">
              {count}
            </p>
          ) : null}
        </div>

        {filters ? <div className="mt-3 flex flex-wrap gap-1.5">{filters}</div> : null}

        {hint ? (
          <div className="mt-3 border-t border-neutral-border/60 pt-3 text-xs text-neutral-text-secondary">
            {hint}
          </div>
        ) : null}
      </div>

      {state === "loading" ? (skeleton ?? <DirectorySkeleton />) : null}

      {state === "error" ? (
        <AdminError text={errorText || "Не удалось загрузить справочник."} onRetry={onRetry} />
      ) : null}

      {state === "ready" && total === 0 ? (
        <AdminEmpty icon={empty.icon} title={empty.title} text={empty.text} action={empty.action} />
      ) : null}

      {state === "ready" && total > 0 && shown === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-12 text-center">
          <span className="material-symbols-outlined text-[34px] text-neutral-text-secondary">
            search_off
          </span>
          <p className="text-sm font-bold text-neutral-text">Ничего не нашлось</p>
          <p className="text-sm text-neutral-text-secondary">Измените запрос.</p>
          <button
            type="button"
            onClick={onResetSearch}
            className="mt-1 text-sm font-bold text-primary transition-colors hover:text-primary-dark"
          >
            Сбросить поиск
          </button>
        </div>
      ) : null}

      {state === "ready" && shown > 0 ? children : null}
    </div>
  );
}

function DirectorySkeleton() {
  return (
    <div className="flex flex-col gap-2">
      {[0, 1, 2, 3, 4].map((row) => (
        <div
          key={row}
          className="flex animate-pulse items-center gap-4 rounded-xl border border-neutral-border bg-white p-4 shadow-sm"
        >
          <div className="size-10 shrink-0 rounded-lg bg-gray-200" />
          <div className="flex-1 space-y-2">
            <div className="h-4 w-40 rounded bg-gray-200" />
            <div className="h-3 w-24 rounded bg-gray-200" />
          </div>
          <div className="h-8 w-16 rounded-lg bg-gray-200" />
        </div>
      ))}
    </div>
  );
}

/** Оттенок плашки значка: у специализаций он различает мастера и эксперта. */
export type RowTone = "primary" | "amber" | "violet";

const TONES: Record<RowTone, string> = {
  primary: "border-primary/20 bg-primary/10 text-primary",
  amber: "border-amber-200 bg-amber-50 text-amber-700",
  violet: "border-violet-200 bg-violet-50 text-violet-700",
};

type DirectoryRowProps = {
  icon: string;
  tone?: RowTone;
  title: React.ReactNode;
  /** Приписки под названием: slug, ID, регион, роль. */
  meta?: React.ReactNode;
  /** Ручка переноса слева от значка. */
  leading?: React.ReactNode;
  /** Название записи для экранного диктора: «Удалить город Киров». */
  label: string;
  onEdit: () => void;
  onDelete: () => void;
  disabled?: boolean;
};

/**
 * Строка справочника.
 *
 * Кнопки правки и удаления видны всегда, а не по наведению, как было в трёх
 * оригиналах из четырёх: `opacity-0 group-hover:opacity-100` на телефоне
 * означает «кнопки нет», потому что наведения там не бывает.
 */
export function DirectoryRow({
  icon,
  tone = "primary",
  title,
  meta,
  leading,
  label,
  onEdit,
  onDelete,
  disabled = false,
}: DirectoryRowProps) {
  return (
    <article className="flex items-center gap-3 rounded-xl border border-neutral-border bg-white p-3 shadow-sm sm:p-4">
      {leading}
      <span
        className={`flex size-10 shrink-0 items-center justify-center rounded-lg border ${TONES[tone]}`}
      >
        <span className="material-symbols-outlined text-[21px]">{icon}</span>
      </span>
      <div className="min-w-0 flex-1">
        {/* Две строки, а не обрезка: справа всегда стоят две кнопки, и на
            телефоне длинное название обрывалось на полуслове. */}
        <p className="line-clamp-2 break-words text-sm font-bold text-neutral-text">{title}</p>
        {meta ? (
          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-neutral-text-secondary">
            {meta}
          </div>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <button
          type="button"
          onClick={onEdit}
          disabled={disabled}
          aria-label={`Изменить: ${label}`}
          title="Изменить"
          className="flex size-9 items-center justify-center rounded-lg border border-neutral-border text-neutral-text-secondary transition-colors hover:bg-gray-50 hover:text-neutral-text disabled:cursor-not-allowed disabled:opacity-40"
        >
          <span className="material-symbols-outlined text-[19px]">edit</span>
        </button>
        <button
          type="button"
          onClick={onDelete}
          disabled={disabled}
          aria-label={`Удалить: ${label}`}
          title="Удалить"
          className="flex size-9 items-center justify-center rounded-lg border border-red-100 text-red-500 transition-colors hover:bg-red-50 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <span className="material-symbols-outlined text-[19px]">delete</span>
        </button>
      </div>
    </article>
  );
}

type DirectoryFormSheetProps = {
  open: boolean;
  onClose: () => void;
  title: string;
  /** Ошибка сервера или проверки: печатается над кнопками. */
  error?: string;
  saving: boolean;
  onSubmit: () => void;
  /** Есть только при правке: создавать и сразу удалять нечего. */
  onDelete?: () => void;
  submitLabel?: string;
  children: React.ReactNode;
};

/**
 * Шторка создания и правки записи справочника.
 *
 * Поверхность — общая `BottomSheet`: на телефоне снизу, выше 768px диалог.
 * На время сохранения шторка запирается целиком (`dismissible={!saving}`):
 * закрыть её на середине запроса значило бы потерять форму, ответ на который
 * уже уехал.
 *
 * Кнопка отправки стоит в подвале, а поля — в теле, поэтому она связана с
 * формой атрибутом `form`, а не вложенностью: подвал `BottomSheet` лежит вне
 * прокручиваемой области и внутрь `<form>` не попадает.
 */
export function DirectoryFormSheet({
  open,
  onClose,
  title,
  error,
  saving,
  onSubmit,
  onDelete,
  submitLabel = "Сохранить",
  children,
}: DirectoryFormSheetProps) {
  const formId = useId();

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!saving}
      title={title}
      footer={
        // Три кнопки подписями не помещались в 320px: «Удалить · Отмена ·
        // Сохранить» это 345px, и «Сохранить» уезжала за край. На телефоне
        // «Удалить» — значок с подписью для скринридера (красный, слева, как
        // и был), а «Сохранить» забирает остаток строки: главная кнопка
        // обязана быть самой большой целью в подвале.
        <div className="flex items-center gap-2.5">
          {onDelete ? (
            <button
              type="button"
              onClick={onDelete}
              disabled={saving}
              aria-label="Удалить"
              className="flex h-12 shrink-0 items-center gap-1.5 rounded-lg px-3 text-[15px] font-bold text-red-600 transition-colors hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <span className="material-symbols-outlined text-[22px] sm:text-[19px]">delete</span>
              <span className="hidden sm:inline">Удалить</span>
            </button>
          ) : null}
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="ml-auto h-12 shrink-0 rounded-lg border border-[#d1d5db] bg-white px-4 text-[15px] font-bold text-gray-700 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Отмена
          </button>
          <button
            type="submit"
            form={formId}
            disabled={saving}
            className="h-12 flex-1 rounded-lg bg-primary px-5 text-[15px] font-bold text-white transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-60 sm:flex-none"
          >
            {saving ? "Сохраняем…" : submitLabel}
          </button>
        </div>
      }
    >
      <form
        id={formId}
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          if (!saving) onSubmit();
        }}
        className="flex flex-col gap-4"
      >
        {children}
        {error ? (
          <p className="flex items-start gap-1.5 text-sm text-red-600" role="alert">
            <span className="material-symbols-outlined mt-px text-[17px]">error</span>
            <span>{error}</span>
          </p>
        ) : null}
      </form>
    </BottomSheet>
  );
}

type DirectoryFieldProps = {
  label: string;
  required?: boolean;
  /** Пояснение под полем. */
  hint?: React.ReactNode;
  /**
   * Счётчик символов: длина и предел.
   *
   * Предел берётся из модели api-server, а не из старого шаблона. Счётчик,
   * обещающий больше, чем сервер примет, кончается отказом 422 по-английски и
   * без объяснения: так уже случилось на профиле компании.
   */
  counter?: { length: number; max: number };
  children: React.ReactNode;
};

export function DirectoryField({
  label,
  required = false,
  hint,
  counter,
  children,
}: DirectoryFieldProps) {
  return (
    <label className="block">
      <span className="block text-sm font-medium text-neutral-text">
        {label}
        {required ? <span className="text-red-500"> *</span> : null}
      </span>
      <span className="mt-1.5 block">{children}</span>
      {hint || counter ? (
        <span className="mt-1.5 flex items-start justify-between gap-3">
          <span className="text-xs leading-relaxed text-neutral-text-secondary">{hint}</span>
          {counter ? (
            <span
              className={`shrink-0 text-xs tabular-nums ${
                counter.length > counter.max ? "text-red-600" : "text-neutral-text-secondary"
              }`}
            >
              {counter.length} / {counter.max}
            </span>
          ) : null}
        </span>
      ) : null}
    </label>
  );
}

/** Общий вид текстового поля справочника: одна рамка на четыре формы. */
export const FIELD_CLASS =
  "block h-11 w-full rounded-lg bg-[#f0f2f4] px-4 text-sm text-neutral-text placeholder-neutral-text-secondary transition-colors focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary";

/**
 * Подсветка найденного куска названия.
 *
 * В оригинале городов это была сборка HTML строкой с ручным экранированием
 * четырёх символов. Здесь подсветка — разбиение строки, и вставить разметку из
 * названия города нельзя по устройству JSX.
 */
export function Highlight({ text, query }: { text: string; query: string }) {
  const needle = query.trim().toLowerCase();
  const at = needle ? text.toLowerCase().indexOf(needle) : -1;
  if (at < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, at)}
      <mark className="rounded bg-primary/15 px-0.5 text-primary">
        {text.slice(at, at + needle.length)}
      </mark>
      {text.slice(at + needle.length)}
    </>
  );
}
