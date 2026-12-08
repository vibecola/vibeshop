"use client";

import Link from "next/link";
import { useState } from "react";

import { Icon } from "@/components/icons";
import { apiFetch } from "@/lib/auth-client";
import type { EmailProblem } from "@/lib/session";

/**
 * Почта аккаунта отвечает отказом: письма о заявках и заказах до человека не доходят.
 *
 * Письмом об этом не скажешь — почта и не работает, — поэтому плашка над страницей.
 * Уходит сама, когда адрес сменили (api-server ищет отказы по текущему адресу), или по
 * «Адрес верный» — до следующего отказа.
 */
export function EmailProblemBanner({ problem }: { problem: EmailProblem }) {
  const [hidden, setHidden] = useState(false);
  if (hidden) return null;

  const dismiss = () => {
    // Скрываем сразу: ответ сервера тут ничего не меняет для человека, а повтор
    // при сбое — следующая загрузка страницы, где плашка просто вернётся.
    setHidden(true);
    void apiFetch("/api/users/me/email-problem/dismiss", { method: "POST" });
  };

  return (
    <div className="mx-auto w-full max-w-page px-4 pt-4 md:px-8">
      <div
        role="alert"
        className="flex flex-col gap-3 rounded-2xl border border-red-200 bg-red-50 p-4 sm:flex-row sm:items-center"
      >
        <Icon name="unsubscribe" className="hidden shrink-0 text-2xl text-red-600 sm:block" />
        <p className="min-w-0 flex-1 text-sm text-neutral-text">
          <span className="font-bold">Письма на {problem.address} не доходят</span>
          <span className="text-neutral-text-secondary"> — {problem.reason}.</span>
        </p>
        <div className="flex shrink-0 gap-2">
          <Link
            href="/account"
            className="inline-flex h-11 items-center rounded-[10px] bg-red-600 px-4 text-sm font-bold text-white transition-[scale,background-color] duration-fast active:scale-[0.97] md:h-9 md:px-3 md:text-[13px] md:hover:bg-red-700"
          >
            Изменить почту
          </Link>
          <button
            type="button"
            onClick={dismiss}
            className="inline-flex h-11 items-center rounded-[10px] border border-red-200 bg-white px-4 text-sm font-bold text-neutral-text transition-[scale,background-color] duration-fast active:scale-[0.97] md:h-9 md:px-3 md:text-[13px] md:hover:bg-red-50"
          >
            Адрес верный
          </button>
        </div>
      </div>
    </div>
  );
}
