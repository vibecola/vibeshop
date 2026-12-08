"use client";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";

/**
 * Фильтры списка на телефоне: кнопка «Фильтры · N» и шторка с ними.
 *
 * Ряд из трёх-пяти отборов на широком экране занимает одну строку; на
 * телефоне тот же ряд превращался в шесть-восемь строк по 40px — журнал и
 * заказы начинались через экран прокрутки, а платежи через полтора. Фильтры
 * нужны раз в сессию, список — всегда, и место у первого экрана должно быть
 * у списка.
 *
 * Поэтому на телефоне снаружи остаются поиск и, если есть, один быстрый
 * сегмент (период, статус), а всё прочее уезжает в эту шторку. Что отобрано,
 * видно и при закрытой шторке: число на кнопке и чипы, которые экран рисует
 * сам, — они у каждого свои.
 *
 * Отбор применяется сразу, как и на широком экране: контролы внутри те же
 * компоненты с тем же состоянием, а «Показать» только закрывает шторку. Иначе
 * у одного набора фильтров было бы два поведения — сразу на десктопе и по
 * кнопке на телефоне.
 *
 * Кнопка и шторка — две части одной вещи и лежат в одном файле: у них общий
 * счётчик активных отборов, и разойтись в подписи «N» они не должны.
 */

export function FiltersButton({
  count,
  onClick,
  label = "Фильтры",
  className = "",
}: {
  /** Сколько отборов отличается от значения по умолчанию. */
  count: number;
  onClick: () => void;
  label?: string;
  className?: string;
}) {
  const narrowed = count > 0;
  return (
    <button
      type="button"
      onClick={onClick}
      aria-haspopup="dialog"
      className={`flex h-11 shrink-0 items-center gap-1.5 rounded-lg border px-3.5 text-sm font-bold transition-colors ${
        narrowed
          ? "border-primary bg-primary/[0.06] text-primary"
          : "border-neutral-border bg-white text-neutral-text hover:border-gray-300"
      } ${className}`}
    >
      <Icon name="tune" className="text-xl" />
      {label}
      {narrowed ? (
        <span className="flex size-5 items-center justify-center rounded-full bg-primary text-[11px] font-bold text-white">
          {count}
        </span>
      ) : null}
    </button>
  );
}

export function FiltersSheet({
  open,
  onClose,
  count,
  onReset,
  title = "Фильтры",
  children,
}: {
  open: boolean;
  onClose: () => void;
  /** То же число, что на кнопке: «Сбросить» гаснет, когда сбрасывать нечего. */
  count: number;
  onReset: () => void;
  title?: string;
  children: React.ReactNode;
}) {
  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={title}
      footer={
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={onReset}
            disabled={count === 0}
            className="h-12 rounded-lg border border-[#d1d5db] bg-white px-4 text-[15px] font-bold text-gray-700 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Сбросить
          </button>
          <button
            type="button"
            onClick={onClose}
            className="h-12 flex-1 rounded-lg bg-primary px-5 text-[15px] font-bold text-white transition-colors hover:bg-primary-dark"
          >
            Показать
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">{children}</div>
    </BottomSheet>
  );
}

/**
 * Подпись над контролом внутри шторки: на широком экране подпись стоит в
 * самой кнопке («Тип объекта: любой»), в шторке контролы шире, и подпись
 * сверху читается быстрее.
 */
export function FilterField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-xs font-bold uppercase tracking-wide text-neutral-text-secondary">
        {label}
      </span>
      {children}
    </div>
  );
}
