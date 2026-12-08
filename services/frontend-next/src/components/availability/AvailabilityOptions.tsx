"use client";

import { useEffect, useId, useState } from "react";

import { Icon } from "@/components/icons";
import { DateField } from "@/components/ui/DateField";
import {
  BUSY_UNTIL_MAX_DAYS,
  confirmedAgo,
  humanDay,
  isoInDays,
  unconfirmedReason,
  type AvailabilityStatus,
} from "@/lib/availability";

import { useAvailability } from "./AvailabilityContext";

/**
 * Три варианта занятости и детали выбранного — общая часть секции профиля и
 * шторки в каркасе.
 *
 * «Свободен» и «Не принимаю заказы» сохраняются по нажатию: спрашивать там
 * больше нечего. «Занят до даты» по нажатию только раскрывается — у него есть
 * второй вопрос, и записать статус с датой, которую человек не выбирал, значило
 * бы показать клиентам срок, который придумали мы. Дата уезжает кнопкой.
 *
 * Повторное нажатие «Свободен» — это подтверждение: сервер двигает срок на
 * любой записи статуса, и отдельной ручки «подтвердить» нет.
 */

const QUICK = [
  { label: "Через неделю", days: 7 },
  { label: "Через 2 недели", days: 14 },
  { label: "Через месяц", days: 30 },
] as const;

const OPTIONS: { status: AvailabilityStatus; title: string; hint: string }[] = [
  { status: "available", title: "Свободен", hint: "Готов брать заказы" },
  { status: "busy", title: "Занят до даты", hint: "Клиент увидит, когда вы освободитесь" },
  {
    status: "not_accepting",
    title: "Не принимаю заказы",
    hint: "Вас не будет в списке мастеров",
  },
];

export function AvailabilityOptions({
  stacked = false,
}: {
  /** Всегда столбиком: в шторке трём карточкам в ряд тесно и на широком экране. */
  stacked?: boolean;
}) {
  const context = useAvailability();
  const availability = context?.availability ?? null;
  // Вариантов на странице бывает два сразу — секция профиля и шторка каркаса,
  // которая в закрытом виде не размонтируется. Общий id связал бы подпись
  // шторки с полем профиля.
  const dateId = useId();

  // Что раскрыто: обычно сохранённый статус, но «Занят до даты» раскрывается
  // до сохранения — пока человек выбирает число.
  const [draftBusy, setDraftBusy] = useState(false);
  const [date, setDate] = useState(availability?.busy_until ?? isoInDays(14));

  // Статус сменили в другом месте (плашка, шторка) — черновик больше не про
  // текущее состояние.
  useEffect(() => {
    setDraftBusy(false);
    if (availability?.busy_until) setDate(availability.busy_until);
  }, [availability?.status, availability?.busy_until]);

  if (!context || !availability) return null;
  const { save, saving } = context;

  const shown: AvailabilityStatus = draftBusy ? "busy" : availability.status;
  const stale = availability.state === "unconfirmed";
  const today = isoInDays(0);
  const dateValid = !!date && date >= today && date <= isoInDays(BUSY_UNTIL_MAX_DAYS);
  const dateChanged = availability.status !== "busy" || date !== availability.busy_until;

  const pick = (status: AvailabilityStatus) => {
    if (saving) return;
    if (status === "busy") {
      setDraftBusy(true);
      return;
    }
    setDraftBusy(false);
    void save(status);
  };

  return (
    <div className="flex flex-col gap-3">
      <div
        role="radiogroup"
        aria-label="Занятость"
        className={`grid grid-cols-1 gap-2 ${stacked ? "" : "md:grid-cols-3 md:gap-3"}`}
      >
        {OPTIONS.map((option) => {
          const active = shown === option.status;
          // Протухший «свободен» выбран, но не горит: метки у клиентов нет, и
          // синяя рамка обещала бы обратное.
          const dimmed = active && stale && !draftBusy;
          return (
            <button
              key={option.status}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={saving}
              onClick={() => pick(option.status)}
              className={`flex min-h-[60px] w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-left transition-[scale,border-color,background-color] duration-fast ease-out active:scale-[0.985] disabled:cursor-progress ${
                stacked ? "" : "md:min-h-[84px] md:items-start md:py-3.5"
              } ${
                active && !dimmed
                  ? "border-primary bg-primary/[0.06]"
                  : dimmed
                    ? "border-gray-400 bg-white"
                    : "border-gray-200 bg-white md:hover:border-gray-300"
              }`}
            >
              <Icon
                name={active ? "radio_button_checked" : "radio_button_unchecked"}
                className={`shrink-0 text-[22px] ${
                  active && !dimmed ? "text-primary" : "text-gray-400"
                }`}
              />
              <span className="min-w-0 flex-1">
                <span className="block text-[15px] font-bold leading-tight text-neutral-text">
                  {option.title}
                </span>
                <span className="mt-0.5 block text-[13px] leading-snug text-neutral-text-secondary">
                  {option.hint}
                </span>
              </span>
            </button>
          );
        })}
      </div>

      {shown === "available" && !stale ? (
        <div className="flex flex-col gap-2.5 md:flex-row md:items-center md:justify-between md:gap-4">
          <p className="flex items-start gap-1.5 text-[13px] leading-snug text-emerald-700 md:text-sm">
            <Icon name="check_circle" className="mt-px shrink-0 text-base" />
            <span>
              Подтверждено {confirmedAgo(availability.confirmed_at)}
              {availability.confirm_by ? ` · действует до ${humanDay(availability.confirm_by)}` : ""}
            </span>
          </p>
          <button
            type="button"
            disabled={saving}
            onClick={() => void save("available")}
            className="h-11 shrink-0 rounded-xl border border-primary bg-white px-4 text-sm font-bold text-primary transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:opacity-60 md:hover:bg-primary/5"
          >
            Подтвердить, что свободен
          </button>
        </div>
      ) : null}

      {shown === "available" && stale ? (
        <div className="flex flex-col gap-2.5 rounded-xl bg-amber-50 p-3 md:flex-row md:items-center md:justify-between md:gap-4 md:px-4">
          <p className="text-[13px] leading-snug text-amber-900 md:text-sm">
            <b>Вы ещё свободны?</b> {unconfirmedReason(availability)} Клиенты не видят метку
            «Свободен», и вы стоите ниже в списке.
          </p>
          <button
            type="button"
            disabled={saving}
            onClick={() => void save("available")}
            className="h-11 shrink-0 rounded-xl bg-primary px-5 text-sm font-bold text-white transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:opacity-60 md:hover:bg-blue-600"
          >
            Да, свободен
          </button>
        </div>
      ) : null}

      {shown === "busy" ? (
        <div className="flex flex-col gap-2.5">
          {availability.status === "busy" && stale && !draftBusy ? (
            <p className="rounded-xl bg-amber-50 px-3 py-2.5 text-[13px] leading-snug text-amber-900 md:text-sm">
              {unconfirmedReason(availability)} Выберите новую дату или отметьте, что свободны.
            </p>
          ) : null}
          <div className="flex flex-col gap-2.5 md:flex-row md:items-end md:gap-3">
            <div className="md:w-56">
              <label htmlFor={dateId} className="mb-1.5 block text-[13px] font-bold text-gray-700">
                Освобожусь
              </label>
              <DateField
                id={dateId}
                tone="filled"
                value={date}
                min={today}
                max={isoInDays(BUSY_UNTIL_MAX_DAYS)}
                onChange={setDate}
              />
            </div>
            <div className="flex flex-wrap gap-2">
              {QUICK.map((quick) => (
                <button
                  key={quick.days}
                  type="button"
                  onClick={() => setDate(isoInDays(quick.days))}
                  className="h-11 rounded-full bg-[#f0f2f4] px-3.5 text-[13px] font-bold text-neutral-text transition-[scale,background-color] duration-fast ease-out active:scale-95 md:h-[42px] md:hover:bg-gray-200"
                >
                  {quick.label}
                </button>
              ))}
            </div>
          </div>
          <div className="flex flex-col gap-2.5 md:flex-row md:items-center md:justify-between md:gap-4">
            <p className="text-[13px] leading-snug text-neutral-text-secondary md:text-sm">
              {dateValid
                ? `Клиенты увидят: «Освободится ${humanDay(date)}». На следующий день спросим, свободны ли вы.`
                : "Выберите дату не раньше сегодняшней и не дальше года."}
            </p>
            {dateChanged || draftBusy ? (
              <button
                type="button"
                disabled={saving || !dateValid}
                onClick={() => void save("busy", date)}
                className="h-11 shrink-0 rounded-xl bg-primary px-5 text-sm font-bold text-white transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:opacity-60 md:hover:bg-blue-600"
              >
                Сохранить дату
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {shown === "not_accepting" ? (
        <p className="text-[13px] leading-snug text-neutral-text-secondary md:text-sm">
          По имени и по прямой ссылке профиль открывается, на нём написано «Сейчас не принимает
          заказы». Вернуться можно в любой момент.
        </p>
      ) : null}
    </div>
  );
}
