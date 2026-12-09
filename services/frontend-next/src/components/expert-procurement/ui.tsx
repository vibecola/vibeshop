"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { PageColumn } from "@/components/cabinet/PageColumn";
import { FIELD } from "@/components/cabinet/sections";
import { Icon, type IconName } from "@/components/icons";

/**
 * Мелкие детали раздела комплектации: плашка статуса, миниатюра файла, пустое
 * состояние, поле поиска, кнопки. Плашка своя: `StatusPill` говорит про
 * публикацию («виден покупателям»), а здесь статусы проекта и предложения.
 */

/** На телефоне 16 px: мельче iPhone увеличивает страницу при фокусе. */
export const INPUT = `${FIELD} max-md:text-base`;

export const LABEL = "mb-1.5 block text-[13px] font-bold text-[#14171F]";

export const BTN_PRIMARY =
  "inline-flex h-11 min-w-11 shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-[12px] bg-[#0B63E5] px-4 text-sm font-bold text-white shadow-[0_6px_16px_rgba(11,99,229,0.22)] transition-[scale,background-color] duration-fast ease-out active:scale-[0.97] disabled:bg-[#DCE6F5] disabled:text-[#5B6B85] disabled:shadow-none disabled:opacity-100 pointer-fine:h-10 md:px-4 md:text-[13px] md:hover:bg-[#0851BE]";

export const BTN_LINE =
  "inline-flex h-11 shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-[12px] border border-[#DCE3EE] bg-white px-4 text-sm font-bold text-[#14171F] transition-[scale,background-color] duration-fast ease-out active:scale-[0.97] disabled:opacity-50 pointer-fine:h-10 md:px-3.5 md:text-[13px] md:hover:bg-[#EEF1F5]";

export const BTN_LINK =
  "inline-flex min-h-11 items-center text-[13px] font-bold text-[#0B63E5] transition-colors pointer-fine:min-h-0 md:hover:text-[#0851BE]";

/** Цветовые пары плашек «Заявка 1», «Заявка 2»… из прототипа v2. */
const REQUEST_BADGE_PALETTE = [
  "bg-[#DCEBFF] text-[#0B4FB8]",
  "bg-[#FFE6CF] text-[#8A4108]",
  "bg-[#D6F1E5] text-[#16654A]",
  "bg-[#E9E3FF] text-[#4B33A8]",
  "bg-[#FBE0ED] text-[#8A2B5E]",
  "bg-[#FFF0BF] text-[#6B5200]",
] as const;

export function requestBadgeTone(index: number): string {
  return REQUEST_BADGE_PALETTE[Math.abs(index) % REQUEST_BADGE_PALETTE.length];
}

const TONES = {
  blue: "bg-[#EAF2FE] text-[#0B4FB8]",
  gray: "bg-[#F1F3F6] text-[#374151]",
  green: "bg-[#E1F5E6] text-[#14602F]",
  amber: "bg-[#FFF3DA] text-[#8A5A00]",
  red: "bg-[#FDECEB] text-[#B42318]",
} as const;

export function ProcPill({
  tone,
  children,
}: {
  tone: keyof typeof TONES;
  children: React.ReactNode;
}) {
  return (
    <span
      className={`inline-flex h-6 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 text-xs font-bold ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}

export function BackLink({
  href,
  children,
}: {
  href: string;
  children: React.ReactNode;
}) {
  return (
    <Link
      prefetch={false}
      href={href}
      className="-my-1 inline-flex min-h-11 max-w-full items-center gap-1 self-start text-[13px] font-bold text-neutral-text-secondary transition-colors pointer-fine:min-h-0 md:hover:text-neutral-text"
    >
      <Icon name="arrow_back" className="shrink-0 text-base" />
      <span className="truncate">{children}</span>
    </Link>
  );
}

export function SearchField({
  value,
  onChange,
  label,
  placeholder,
  autofocus = false,
  onKeyDown,
  className = "",
}: {
  value: string;
  onChange: (value: string) => void;
  label: string;
  placeholder: string;
  autofocus?: boolean;
  onKeyDown?: React.KeyboardEventHandler<HTMLInputElement>;
  className?: string;
}) {
  return (
    <div className={`relative ${className}`}>
      <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
        <Icon name="search" className="text-xl text-gray-400" />
      </div>
      <input
        value={value}
        onChange={(event) => onChange(event.target.value)}
        type="search"
        aria-label={label}
        placeholder={placeholder}
        autoComplete="off"
        data-autofocus={autofocus ? "" : undefined}
        onKeyDown={onKeyDown}
        className="block h-11 w-full rounded-[10px] border-none bg-[#f0f2f4] pl-10 pr-3 text-base text-gray-900 placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary md:text-sm"
      />
    </div>
  );
}

export function EmptyCard({
  icon,
  disc = false,
  title,
  text,
  children,
}: {
  icon?: IconName;
  disc?: boolean;
  title: string;
  text?: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-gray-100 bg-white px-6 py-10 text-center shadow-sm">
      {icon ? (
        disc ? (
          <span className="flex size-14 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <Icon name={icon} className="text-[28px]" />
          </span>
        ) : (
          <Icon name={icon} className="text-[44px] text-gray-300" />
        )
      ) : null}
      <p className="text-[15px] font-bold text-neutral-text">{title}</p>
      {text ? (
        <p className="max-w-sm text-sm leading-5 text-neutral-text-secondary">
          {text}
        </p>
      ) : null}
      {children}
    </div>
  );
}

export function ErrorCard({
  text,
  onRetry,
}: {
  text: string;
  onRetry: () => void;
}) {
  return (
    <EmptyCard icon="cloud_off" title="Не удалось загрузить" text={text}>
      <button type="button" onClick={onRetry} className={BTN_LINE}>
        <Icon name="refresh" className="text-lg" />
        Повторить
      </button>
    </EmptyCard>
  );
}

export function RowsSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="flex flex-col gap-3">
      {Array.from({ length: rows }, (_, index) => (
        <div
          key={index}
          className="h-[84px] animate-pulse rounded-xl border border-gray-100 bg-white"
        />
      ))}
    </div>
  );
}

const LOCKED = {
  designer: {
    title: "Откроется после проверки профиля",
    text: "Проекты уходят компаниям, поэтому раздел доступен только проверенным дизайнерам.",
    href: "/expert/profile",
  },
  company: {
    title: "Откроется после проверки компании",
    text: "Дизайнеры просят здесь подобрать товары для проектов, а отвечать могут проверенные компании с опубликованным профилем.",
    href: "/profile",
  },
} as const;

/**
 * Пункт меню виден всем, а сам раздел — только проверенным: без проверки сервер
 * отвечает 403 (дизайнеру) или пустым списком (компании), экран объясняет заранее.
 */
export function LockedScreen({
  audience = "designer",
}: {
  audience?: keyof typeof LOCKED;
}) {
  const copy = LOCKED[audience];
  return (
    <PageColumn width="narrow">
      <h1 className="text-2xl font-bold leading-7 tracking-tight text-neutral-text">
        Комплектация
      </h1>
      <EmptyCard icon="lock" disc title={copy.title} text={copy.text}>
        <Link prefetch={false} href={copy.href} className={BTN_LINE}>
          Перейти к профилю
        </Link>
      </EmptyCard>
    </PageColumn>
  );
}

/** Что миниатюре даёт `useSortable`: место, начало перетаскивания, Alt + стрелка. */
export type SortableItemProps = {
  ref: (el: HTMLElement | null) => void;
  onPointerDown?: (event: React.PointerEvent<HTMLElement>) => void;
  onKeyDown?: (event: React.KeyboardEvent<HTMLElement>) => void;
  tabIndex?: number;
};

/**
 * Миниатюра файла проекта. Картинка, которую браузер не умеет показать (HEIC до
 * загрузки), падает на значок, а не на сломанный рисунок.
 *
 * Фото открывается просмотром на странице (`onOpen`), а не ссылкой на файл в
 * новой вкладке: та выкидывала из кабинета. Ссылкой (`href`) открывается только
 * PDF — его сайт сам не показывает.
 */
export function FileThumb({
  src,
  name,
  pdf,
  href,
  onOpen,
  onRemove,
  onRetry,
  busy = false,
  failed = false,
  sortable,
  dragging = false,
  size = "small",
}: {
  src: string | null;
  name: string;
  pdf: boolean;
  /** Только для PDF: фото открывается `onOpen`. */
  href?: string;
  /** Раскрыть фото поверх страницы. */
  onOpen?: () => void;
  onRemove?: () => void;
  /** Загрузка не вышла: плитка становится кнопкой повтора. */
  onRetry?: () => void;
  busy?: boolean;
  failed?: boolean;
  /** Миниатюру можно взять и переставить. */
  sortable?: SortableItemProps;
  /** Её сейчас тащат: едет поверх соседей, с тенью. */
  dragging?: boolean;
  /** `large` — плитка во всю ячейку сетки (страница проекта), `small` — 96 px. */
  size?: "small" | "large";
}) {
  const [broken, setBroken] = useState(false);
  const picture =
    src && !pdf && !broken ? (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={src}
        alt=""
        loading="lazy"
        draggable={false}
        onError={() => setBroken(true)}
        className="size-full object-cover"
      />
    ) : (
      <span className="flex size-full items-center justify-center bg-[#f0f2f4] text-neutral-text-secondary">
        <Icon name={pdf ? "picture_as_pdf" : "image"} className="text-[28px]" />
      </span>
    );

  return (
    <figure
      {...sortable}
      role={onOpen ? "button" : undefined}
      tabIndex={sortable?.tabIndex ?? (onOpen ? 0 : undefined)}
      aria-roledescription={sortable ? "перетаскиваемый файл" : undefined}
      aria-label={name}
      // Не кнопка-элемент, а щелчок по самой миниатюре: с кнопки перетаскивание
      // не начинается, а фото должно и открываться, и переставляться.
      onClick={onOpen}
      onKeyDown={(event) => {
        sortable?.onKeyDown?.(event);
        if (
          !event.defaultPrevented &&
          onOpen &&
          event.target === event.currentTarget &&
          (event.key === "Enter" || event.key === " ")
        ) {
          event.preventDefault();
          onOpen();
        }
      }}
      className={`relative m-0 ${size === "large" ? "w-full min-w-0" : "w-24"} ${
        onOpen && !sortable ? "cursor-zoom-in" : ""
      } ${
        sortable
          ? "cursor-grab touch-manipulation select-none rounded-[10px] outline-none [-webkit-touch-callout:none] focus-visible:ring-2 focus-visible:ring-primary"
          : ""
      } ${dragging ? "z-10 cursor-grabbing" : ""}`}
    >
      <div
        className={`${
          size === "large"
            ? "aspect-[4/3] rounded-xl"
            : "h-[72px] rounded-[10px]"
        } overflow-hidden transition-shadow duration-fast ease-out ${
          busy ? "opacity-50" : ""
        } ${failed ? "ring-2 ring-red-400" : ""} ${
          dragging ? "shadow-[0_24px_48px_-12px_rgba(0,0,0,0.35)]" : ""
        }`}
      >
        {href ? (
          <a
            href={href}
            target="_blank"
            rel="noreferrer"
            aria-label={name}
            draggable={false}
            className="block size-full"
          >
            {picture}
          </a>
        ) : (
          picture
        )}
      </div>
      {/* Имя подписано только у PDF: фото узнают по картинке, а PDF без имени —
          одинаковые значки. Для диктора имя есть всегда, в aria-label. */}
      {pdf ? (
        <figcaption className="mt-1 truncate text-[11px] text-neutral-text-secondary">
          {name}
        </figcaption>
      ) : null}
      {busy ? (
        <span
          role="status"
          aria-label={`Загружается: ${name}`}
          className={`pointer-events-none absolute inset-x-0 top-0 flex items-center justify-center ${
            size === "large"
              ? "aspect-[4/3] rounded-xl"
              : "h-[72px] rounded-[10px]"
          }`}
        >
          <span
            className={`flex items-center justify-center rounded-full bg-white/90 shadow-sm ${
              size === "large" ? "size-10" : "size-8"
            }`}
          >
            <Icon
              name="progress_activity"
              className={`animate-spin text-primary ${size === "large" ? "text-2xl" : "text-xl"}`}
            />
          </span>
        </span>
      ) : null}
      {onRetry ? (
        <button
          type="button"
          // Щелчок по кнопкам на плитке не должен всплыть до самой плитки и
          // открыть просмотр.
          onClick={(event) => {
            event.stopPropagation();
            onRetry();
          }}
          aria-label={`Загрузить ещё раз: ${name}`}
          className={`absolute inset-x-0 top-0 flex items-center justify-center bg-white/70 text-red-600 ${
            size === "large"
              ? "aspect-[4/3] rounded-xl"
              : "h-[72px] rounded-[10px]"
          }`}
        >
          <Icon name="refresh" className="text-2xl" />
        </button>
      ) : null}
      {onRemove ? (
        <button
          type="button"
          onClick={(event) => {
            event.stopPropagation();
            onRemove();
          }}
          disabled={busy}
          aria-label={`Убрать ${name}`}
          className="absolute right-0 top-0 flex size-11 items-start justify-end p-1 disabled:opacity-0"
        >
          <span className="flex size-5 items-center justify-center rounded-full bg-black/60 text-white">
            <Icon name="close" className="text-sm" />
          </span>
        </button>
      ) : null}
    </figure>
  );
}

/** Маленькое меню строки: две редкие команды не стоят двух кнопок в каждой строке. */
export function RowMenu({
  label,
  disabled,
  items,
}: {
  label: string;
  disabled: boolean;
  items: {
    label: string;
    hint?: string;
    danger?: boolean;
    onClick: () => void;
  }[];
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (event: MouseEvent | TouchEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    };
    const esc = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("touchstart", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("touchstart", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  return (
    <div ref={box} className="relative shrink-0">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        disabled={disabled}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        className="flex size-11 items-center justify-center rounded-[12px] border border-[#E4E7EC] bg-white text-[#374151] transition-colors disabled:opacity-50 pointer-fine:size-10 md:hover:bg-[#F7F9FC] md:hover:text-[#14171F]"
      >
        <Icon name="more_horiz" className="text-xl" />
      </button>
      {open ? (
        <div
          role="menu"
          className="absolute right-0 top-full z-50 mt-1.5 w-60 max-w-[80vw] overflow-hidden rounded-[14px] border border-[#E4E7EC] bg-white p-1.5 shadow-[0_16px_40px_rgba(16,24,40,0.16)]"
        >
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                item.onClick();
              }}
              className={`flex min-h-11 w-full flex-col justify-center rounded-[10px] px-3 py-2 text-left text-sm font-bold transition-colors ${
                item.danger
                  ? "text-[#B42318] md:hover:bg-[#FDECEB]"
                  : "text-[#14171F] md:hover:bg-[#F1F3F6]"
              }`}
            >
              {item.label}
              {item.hint ? (
                <span className="text-xs font-normal text-[#4B5563]">
                  {item.hint}
                </span>
              ) : null}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

