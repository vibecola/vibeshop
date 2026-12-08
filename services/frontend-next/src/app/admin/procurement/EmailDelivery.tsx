"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { fetchEmailProblems, type AdminRecipient } from "@/lib/admin-procurement";
import { num } from "@/lib/format";

/**
 * Что стало с рассылкой заявки. Без счётчиков «разослали N»: на них нечего сделать.
 *
 * Сверху — кому письмо не дошло и почему: это то, с чем админ может что-то сделать
 * (позвонить, попросить сменить адрес). Кто открыл заявку — одной строкой, список в панели:
 * у широкой категории это десятки компаний, и на карточке они вытеснили бы предложения.
 * Предложения компаний показаны ниже на карточке отдельно, здесь их не повторяем.
 */

const SHORT = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});

export function shortDateTime(value: string): string {
  return SHORT.format(new Date(value)).replace(".", "");
}

/** Почему письмо этой компании не пришло; `null` — пришло или его и не должно было быть. */
function undeliveredReason(row: AdminRecipient): string | null {
  switch (row.email_status) {
    case "bounced":
      // «такого почтового ящика нет: 550 5.1.1 …» → «такого почтового ящика нет»
      return row.email_error?.split(": ")[0] || "почтовый сервер компании отказал";
    case "failed":
      return "наш сервер не смог отправить";
    case "no_address":
      return "у компании не указана почта";
    case "disabled":
      return "компания сама выключила письма о заявках";
    default:
      return null;
  }
}

const SOURCE = { email: "по ссылке из письма", push: "из уведомления", cabinet: "в кабинете" } as const;

const BOX = "rounded-2xl border border-gray-100 bg-white shadow-sm";
const HEAD = "px-5 pt-4 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary";

function CompanyLink({ row }: { row: AdminRecipient }) {
  return (
    <Link
      href={`/admin/companies/${row.company_id}`}
      className="min-w-0 truncate text-sm font-bold text-neutral-text hover:text-primary"
    >
      {row.company_name}
    </Link>
  );
}

export function RecipientsBox({ recipients }: { recipients: AdminRecipient[] }) {
  const [open, setOpen] = useState(false);
  const notified = recipients.filter((row) => row.notified_at !== null);
  if (notified.length === 0) return null;

  const undelivered = notified.flatMap((row) => {
    const reason = undeliveredReason(row);
    return reason ? [{ row, reason }] : [];
  });
  const opened = recipients.filter((row) => row.viewed);
  const notOpened = notified.filter((row) => !row.viewed);

  return (
    <>
      {undelivered.length ? (
        <div className="rounded-2xl border border-red-200 bg-red-50/60 shadow-sm">
          <p className={`${HEAD} !text-red-700`}>Письмо о заявке не дошло</p>
          <ul className="mt-2">
            {undelivered.map(({ row, reason }) => (
              <li
                key={row.company_id}
                className="flex flex-col gap-0.5 border-t border-red-100 px-5 py-3 sm:flex-row sm:items-baseline sm:justify-between sm:gap-4"
              >
                <CompanyLink row={row} />
                <span className="text-[13px] text-red-700" title={row.email_error ?? undefined}>
                  {reason}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <button
        type="button"
        onClick={() => setOpen(true)}
        className={`${BOX} flex min-h-11 w-full items-center justify-between gap-3 px-5 py-3 text-left transition-[scale,background-color] duration-fast active:scale-[0.99] md:hover:bg-gray-50`}
      >
        <span className="text-sm font-bold text-neutral-text">Открыли заявку</span>
        <span className="flex items-center gap-1 text-[13px] text-neutral-text-secondary">
          {opened.length ? `${num(opened.length)} из ${num(notified.length)}` : "пока никто"}
          <Icon name="chevron_right" className="text-[20px]" />
        </span>
      </button>

      <BottomSheet
        open={open}
        onClose={() => setOpen(false)}
        title="Открыли заявку"
        subtitle={`${num(opened.length)} из ${num(notified.length)} компаний, которым её разослали`}
      >
        {opened.length ? (
          <ul>
            {opened.map((row) => (
              <li
                key={row.company_id}
                className="flex flex-col gap-0.5 border-t border-gray-100 py-3 first:border-0 sm:flex-row sm:items-baseline sm:justify-between sm:gap-4"
              >
                <CompanyLink row={row} />
                <span className="text-[13px] text-neutral-text-secondary">
                  {row.first_viewed_at ? shortDateTime(row.first_viewed_at) : "время не записано"}
                  {row.first_source ? ` · ${SOURCE[row.first_source]}` : null}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="py-2 text-sm text-neutral-text-secondary">Пока никто не открывал</p>
        )}
        {notOpened.length ? (
          <>
            <p className="mt-5 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
              Не открывали
            </p>
            <ul className="mt-1">
              {notOpened.map((row) => (
                <li key={row.company_id} className="flex border-t border-gray-100 py-3 first:border-0">
                  <CompanyLink row={row} />
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </BottomSheet>
    </>
  );
}

/**
 * Ссылка в шапке раздела на «Почту»: кабинеты, чья почта отвечает отказом. Нет таких — ссылки нет.
 */
export function EmailProblemsButton() {
  const [count, setCount] = useState(0);

  useEffect(() => {
    let cancelled = false;
    fetchEmailProblems()
      .then((rows) => {
        if (!cancelled) setCount(rows.length);
      })
      .catch(() => undefined); // не главное на экране: без числа просто нет ссылки
    return () => {
      cancelled = true;
    };
  }, []);

  if (!count) return null;

  return (
    <Link
      href="/admin/mail"
      className="inline-flex h-11 items-center gap-1.5 self-start rounded-[10px] border border-red-200 bg-red-50 px-3 text-sm font-bold text-red-600 transition-[scale,background-color] duration-fast active:scale-[0.97] md:h-9 md:text-[13px] md:hover:bg-red-100"
    >
      <Icon name="unsubscribe" className="text-[18px]" />
      Почта не доходит · {num(count)}
    </Link>
  );
}
