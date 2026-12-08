"use client";

import { Icon } from "@/components/icons";
import { availabilityBadge, unconfirmedReason, type AvailabilityTone } from "@/lib/availability";

import { useAvailability } from "./AvailabilityContext";

/**
 * Метка статуса в каркасе кабинета мастера и плашка «Вы ещё свободны?».
 *
 * Метка стоит под именем в сайдбаре и наверху ящика «Ещё» на телефоне: статус
 * меняют раз в несколько недель, но нужен он в любой момент — мастер взял
 * объект и вспомнил про кабинет, стоя в чужой ванной. Отдельный экран под одно
 * поле был бы пустым, а на телефоне ещё и в двух нажатиях.
 */

const TONES: Record<AvailabilityTone, string> = {
  green: "bg-emerald-50 text-emerald-700",
  amber: "bg-amber-100 text-amber-900",
  gray: "bg-gray-100 text-gray-600",
};

export function AvailabilityChip({ className = "" }: { className?: string }) {
  const context = useAvailability();
  if (!context) return null;
  const badge = availabilityBadge(context.availability);

  return (
    <button
      type="button"
      // По `aria-haspopup` сайдбар и ящик «Ещё» понимают, что открывается
      // диалог, и закрываются: иначе шторка легла бы под них.
      aria-haspopup="dialog"
      aria-label={`Занятость: ${badge.text}. Изменить`}
      onClick={context.openSheet}
      className={`flex h-10 w-full items-center justify-between gap-2 rounded-xl px-3 text-left text-[13px] font-bold transition-[scale] duration-fast ease-out active:scale-[0.98] ${TONES[badge.tone]} ${className}`}
    >
      <span className="min-w-0 truncate">{badge.text}</span>
      <Icon name="keyboard_arrow_down" className="shrink-0 text-lg" />
    </button>
  );
}

/**
 * Плашка над экраном, пока статус не подтверждён.
 *
 * Писем в первой версии нет, и это единственное напоминание — поэтому она
 * стоит на каждом экране кабинета, а не только в профиле. В самом профиле её
 * нет: там тот же вопрос задаёт секция «Занятость», и две плашки об одном
 * читались бы как две разные просьбы.
 */
export function AvailabilityBanner() {
  const context = useAvailability();
  if (!context || context.availability.state !== "unconfirmed") return null;
  const { availability, save, saving, openSheet } = context;

  return (
    <div className="mx-auto w-full max-w-page px-4 pt-4 md:px-8 md:pt-6">
      <section className="flex flex-col gap-3 rounded-xl bg-amber-50 p-3.5 md:flex-row md:items-center md:gap-5 md:px-5 md:py-4">
        <div className="min-w-0 flex-1">
          <h2 className="text-[15px] font-bold leading-tight text-amber-950 md:text-base">
            {availability.confirmed_at ? "Вы ещё свободны?" : "Берёте заказы?"}
          </h2>
          <p className="mt-1 text-[13px] leading-snug text-amber-900 md:text-sm">
            {unconfirmedReason(availability)} Клиенты не видят метку «Свободен», и вы стоите ниже в
            списке.
          </p>
        </div>
        <div className="grid shrink-0 grid-cols-2 gap-2 md:flex">
          <button
            type="button"
            disabled={saving}
            onClick={() => void save("available")}
            className="h-12 rounded-xl bg-primary px-4 text-[15px] font-bold text-white transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:opacity-60 md:h-11 md:px-5 md:text-sm md:hover:bg-blue-600"
          >
            Да, свободен
          </button>
          <button
            type="button"
            aria-haspopup="dialog"
            onClick={openSheet}
            className="h-12 rounded-xl border border-amber-300 bg-white px-4 text-[15px] font-bold text-neutral-text transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:h-11 md:px-5 md:text-sm md:hover:bg-amber-100/40"
          >
            Другой статус
          </button>
        </div>
      </section>
    </div>
  );
}
