"use client";

import Link from "next/link";
import { useState } from "react";

import { FilterField, FiltersButton, FiltersSheet } from "@/components/admin/FiltersSheet";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon, type IconName } from "@/components/icons";
import { num } from "@/lib/format";
import {
  SYNC_STATE_CHIP,
  SYNC_STATE_HINT,
  SYNC_STATE_LABEL,
  type SyncState,
} from "@/lib/typesense-admin";

/**
 * Мелочи, общие четырём экранам настроек Typesense.
 *
 * Каталог `_shared` не адрес: имя с подчёркиванием Next в маршрут не
 * превращает. Лежит это здесь, а не в четырёх экранах по копии, потому что
 * вопрос у всех один и тот же: показать состояние записи, дать сузить список и
 * сказать, что стало после синхронизации. Разъехавшись, четыре копии начали бы
 * называть одно состояние по-разному, а человек ходит между этими экранами
 * подряд.
 */

// ─── Состояние записи ────────────────────────────────────────────────────────

export function StateChip({ state }: { state: SyncState }) {
  return (
    <span
      title={SYNC_STATE_HINT[state]}
      className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${SYNC_STATE_CHIP[state]}`}
    >
      {SYNC_STATE_LABEL[state]}
    </span>
  );
}

/**
 * Расшифровка цветов. Печатается только для состояний, которые сейчас на
 * экране: подпись к цвету, которого не видно, это шум.
 */
export function StateLegend({ states }: { states: SyncState[] }) {
  const shown = (["drift", "db_only", "ts_only", "unknown"] as SyncState[]).filter((s) =>
    states.includes(s),
  );
  if (shown.length === 0) return null;
  return (
    <p className="text-xs leading-relaxed text-neutral-text-secondary">
      {shown.map((state) => (
        <span key={state} className="mr-3 inline-block">
          <b className="font-semibold">{SYNC_STATE_LABEL[state]}</b>: {SYNC_STATE_HINT[state]}
        </span>
      ))}
    </p>
  );
}

// ─── Управление списком ──────────────────────────────────────────────────────

export function SearchField({
  value,
  onChange,
  label,
  placeholder,
}: {
  value: string;
  onChange: (value: string) => void;
  label: string;
  placeholder: string;
}) {
  return (
    <label className="w-full min-w-0 sm:max-w-sm">
      <span className="mb-1.5 block text-xs font-semibold text-neutral-text-secondary">
        {label}
      </span>
      <span className="relative block">
        <Icon
          name="search"
          className="pointer-events-none absolute inset-y-0 left-3 my-auto text-[20px] text-gray-400"
        />
        <input
          type="search"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          autoComplete="off"
          className="h-10 w-full rounded-lg border-none bg-[#f0f2f4] py-2 pl-10 pr-4 text-sm text-neutral-text placeholder-gray-500 transition-colors focus:bg-white focus:ring-2 focus:ring-primary"
        />
      </span>
    </label>
  );
}

// Полоса вкладок живёт в `components/admin/Tabs.tsx`: ей же пользуется дашборд,
// и одна полоса на админку лучше двух похожих.

/** Счётчики по состояниям. Нажатие сужает список до одного состояния. */
export function StateCounters({
  counts,
  value,
  onChange,
}: {
  counts: { state: SyncState | "all"; label: string; count: number }[];
  value: SyncState | "all";
  onChange: (value: SyncState | "all") => void;
}) {
  // На телефоне это чипы: текстовая ссылка в 16px пальцем не ловится, а
  // именно этими счётчиками там сужают список чаще всего — шторка фильтров
  // дальше на один тап.
  const phone = usePhone();
  return (
    <div
      className={
        phone
          ? "flex flex-wrap items-center gap-2"
          : "flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-neutral-text-secondary"
      }
    >
      {counts.map((item) => {
        const active = item.state === value;
        return (
          <button
            key={item.state}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(item.state)}
            className={
              phone
                ? `inline-flex h-9 items-center gap-1 rounded-full border px-3 text-[13px] font-semibold transition-colors ${
                    active
                      ? "border-primary bg-primary/[0.06] text-primary"
                      : "border-neutral-border bg-white text-neutral-text-secondary"
                  }`
                : `transition-colors hover:text-neutral-text ${active ? "font-bold text-primary" : ""}`
            }
          >
            {item.label} {num(item.count)}
          </button>
        );
      })}
    </div>
  );
}

/**
 * Отборы списка: на широком экране стоят в полосе как есть, на телефоне
 * уезжают в шторку за кнопкой «Фильтры · N». `aside` — то, что на телефоне
 * стоит в одной строке с кнопкой (счётчик и «обновить»), а на широком экране
 * идёт следом за отборами.
 */
export function ListFilters({
  count,
  onReset,
  aside,
  children,
}: {
  count: number;
  onReset: () => void;
  aside?: React.ReactNode;
  children: React.ReactNode;
}) {
  const phone = usePhone();
  const [open, setOpen] = useState(false);
  if (!phone) {
    return (
      <>
        {children}
        {aside}
      </>
    );
  }
  return (
    <>
      <div className="flex items-center gap-3">
        <FiltersButton count={count} onClick={() => setOpen(true)} className="flex-1 justify-center" />
        {aside}
      </div>
      <FiltersSheet open={open} onClose={() => setOpen(false)} count={count} onReset={onReset}>
        {children}
      </FiltersSheet>
    </>
  );
}

/** Подпись над отбором: в полосе — своя, в шторке — как у соседних экранов. */
export function ToolbarField({ label, children }: { label: string; children: React.ReactNode }) {
  const phone = usePhone();
  if (phone) return <FilterField label={label}>{children}</FilterField>;
  return (
    <div>
      <span className="mb-1.5 block text-xs font-semibold text-neutral-text-secondary">{label}</span>
      {children}
    </div>
  );
}

export type RowAction = {
  key: string;
  label: string;
  icon: IconName;
  danger?: boolean;
  disabled?: boolean;
  /** Ссылка вместо действия: «открыть в песочнице». */
  href?: string;
  run?: () => void;
};

/**
 * Действия строки. На широком экране — `children` как есть (значки в ряд), на
 * телефоне — одна кнопка «⋯» и шторка со списком: три значка по 36px рядом с
 * именем оставляли имени 40–80px, а ссылка в песочницу и вовсе была спрятана
 * без телефонной замены.
 */
export function RowActions({
  title,
  actions,
  children,
}: {
  title: string;
  actions: RowAction[];
  children: React.ReactNode;
}) {
  const phone = usePhone();
  const [open, setOpen] = useState(false);
  if (!phone) return <>{children}</>;
  const itemCls = (danger?: boolean) =>
    `flex min-h-[52px] w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-[15px] font-semibold transition-colors active:bg-gray-100 disabled:opacity-40 ${
      danger ? "text-red-600" : "text-neutral-text"
    }`;
  const iconCls = (danger?: boolean) =>
    `text-[22px] ${danger ? "text-red-500" : "text-neutral-text-secondary"}`;
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        aria-label={`Действия: ${title}`}
        className="-mr-1.5 flex size-10 shrink-0 items-center justify-center rounded-lg text-gray-500 transition-colors active:bg-gray-100"
      >
        <Icon name="more_horiz" className="text-[22px]" />
      </button>
      <BottomSheet open={open} onClose={() => setOpen(false)} title={title}>
        <ul className="-mx-1 flex flex-col">
          {actions.map((action) => (
            <li key={action.key}>
              {action.href ? (
                <Link href={action.href} className={itemCls(action.danger)}>
                  <Icon name={action.icon} className={iconCls(action.danger)} />
                  {action.label}
                </Link>
              ) : (
                <button
                  type="button"
                  disabled={action.disabled}
                  onClick={() => {
                    setOpen(false);
                    action.run?.();
                  }}
                  className={itemCls(action.danger)}
                >
                  <Icon name={action.icon} className={iconCls(action.danger)} />
                  {action.label}
                </button>
              )}
            </li>
          ))}
        </ul>
      </BottomSheet>
    </>
  );
}

// ─── Состояния экрана ────────────────────────────────────────────────────────

export function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="flex flex-col gap-2">
      {Array.from({ length: rows }, (_, i) => (
        <div
          key={i}
          className="flex animate-pulse gap-4 rounded-xl border border-neutral-border bg-white p-4"
        >
          <div className="size-10 rounded-lg bg-gray-200" />
          <div className="flex-1 space-y-2">
            <div className="h-4 w-40 rounded bg-gray-200" />
            <div className="h-3 w-64 max-w-full rounded bg-gray-200" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function ErrorBlock({
  title,
  message,
  onRetry,
}: {
  title: string;
  message: string;
  onRetry: () => void;
}) {
  return (
    <div className="rounded-xl border border-red-200 bg-white px-5 py-12 text-center shadow-sm">
      <Icon name="cloud_off" className="text-[42px] text-red-400" />
      <h2 className="mt-3 font-bold text-neutral-text">{title}</h2>
      <p className="mt-1 text-sm text-neutral-text-secondary">{message}</p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-4 text-sm font-bold text-primary hover:text-primary-dark"
      >
        Повторить
      </button>
    </div>
  );
}

export function EmptyBlock({
  icon,
  title,
  text,
  action,
}: {
  icon: IconName;
  title: string;
  text: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-neutral-border bg-white px-5 py-14 text-center shadow-sm">
      <span className="mx-auto flex size-16 items-center justify-center rounded-2xl bg-primary/10 text-primary">
        <Icon name={icon} className="text-[32px]" />
      </span>
      <h2 className="mt-5 text-lg font-bold text-neutral-text">{title}</h2>
      <p className="mx-auto mt-1 max-w-md text-sm text-neutral-text-secondary">{text}</p>
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  );
}

/**
 * Итог синхронизации, который остаётся на экране.
 *
 * Тостом это быть не может: список имён, на которых сервер споткнулся, читают
 * дольше четырёх секунд, и уехать он не имеет права, пока человек сам не
 * закроет.
 */
export function ReportBanner({
  ok,
  title,
  text,
  onClose,
}: {
  ok: boolean;
  title: string;
  text: string;
  onClose: () => void;
}) {
  return (
    <div
      role="status"
      className={`flex items-start justify-between gap-3 rounded-xl border px-4 py-3 text-sm ${
        ok
          ? "border-emerald-200 bg-emerald-50 text-emerald-800"
          : "border-amber-200 bg-amber-50 text-amber-800"
      }`}
    >
      <div className="flex min-w-0 gap-2">
        <Icon name={ok ? "check_circle" : "warning"} className="mt-0.5 shrink-0 text-[18px]" />
        <div className="min-w-0">
          <b className="block">{title}</b>
          <span className="text-xs">{text}</span>
        </div>
      </div>
      <button
        type="button"
        onClick={onClose}
        aria-label="Закрыть сообщение"
        className="shrink-0 text-current opacity-70 transition-opacity hover:opacity-100"
      >
        <Icon name="close" className="text-[18px]" />
      </button>
    </div>
  );
}

// ─── Кнопки ──────────────────────────────────────────────────────────────────

export function PrimaryButton({
  children,
  onClick,
  disabled,
  type = "button",
  icon,
}: {
  children: React.ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  type?: "button" | "submit";
  icon?: IconName;
}) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      className="inline-flex h-10 shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-40"
    >
      {icon ? <Icon name={icon} className="text-[19px]" /> : null}
      {children}
    </button>
  );
}

export function GhostButton({
  children,
  onClick,
  disabled,
  icon,
  title,
  className = "",
}: {
  children: React.ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  icon?: IconName;
  title?: string;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      className={`inline-flex h-10 shrink-0 items-center justify-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-gray-700 shadow-sm transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40 ${className}`}
    >
      {icon ? <Icon name={icon} className="text-[19px]" /> : null}
      {children}
    </button>
  );
}

export function IconButton({
  icon,
  label,
  onClick,
  disabled,
  tone = "neutral",
}: {
  icon: IconName;
  label: string;
  onClick: () => void;
  disabled?: boolean;
  tone?: "neutral" | "danger";
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      className={`flex size-10 shrink-0 items-center justify-center rounded-lg border transition-colors disabled:cursor-not-allowed disabled:opacity-40 md:size-9 ${
        tone === "danger"
          ? "border-red-200 text-red-500 hover:bg-red-50"
          : "border-neutral-border text-gray-500 hover:bg-gray-50 hover:text-neutral-text"
      }`}
    >
      <Icon name={icon} className="text-[18px]" />
    </button>
  );
}

/** Полоса с рамкой вокруг блока управления списком. */
export function Toolbar({ children }: { children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-neutral-border bg-white p-4 shadow-sm">
      {children}
    </section>
  );
}
