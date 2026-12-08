"use client";

/**
 * Экран отключённого аккаунта — порт inline-скрипта из
 * services/frontend/templates/account_disabled.html.
 *
 * Сюда уводит гейт кабинета (`requireCompanyUser`), когда у пользователя стоит
 * `deleted_at`: аккаунт снят с публикации и будет удалён через 30 дней, но пока
 * его можно вернуть.
 *
 * Восстановление и выход идут через `auth-client`: он обновляет токен под общим
 * локом и говорит соседним вкладкам, что человек вышел. Первый запрос «кто я»
 * — исключение, причина у него в комментарии на месте.
 */
import { useEffect, useState } from "react";

import { Icon } from "@/components/icons";
import { GRACE_DAYS, graceDaysLeft } from "@/lib/account-deletion";
import { apiFetch, logoutAndLeave } from "@/lib/auth-client";

export function AccountDisabledClient() {
  // 30 — не факт, а значение по умолчанию: если /api/users/me не ответил,
  // показываем полный срок. Ошибиться в большую сторону здесь безопаснее:
  // заниженное число торопит с решением, которого сервер не подтверждал.
  const [daysLeft, setDaysLeft] = useState(GRACE_DAYS);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<{ text: string; ok: boolean } | null>(
    null,
  );

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        // Здесь намеренно голый `fetch`, а не `apiFetch`: гейт привёл сюда
        // секунду назад с живой кукой, обновлять нечего. Зато страница без
        // гейта, и гость, набравший адрес руками, получил бы на свой 401 две
        // попытки обновления — то есть два POST на `/api/auth/refresh` с 401,
        // ровно те, за которые CrowdSec банит (см. `fetchCurrentUser`).
        const res = await fetch(`${window.location.origin}/api/users/me`, {
          credentials: "include",
        });
        if (!res.ok) {
          // Гость на странице для владельца отключённого аккаунта — показывать
          // тут нечего, и «сколько дней осталось» без сессии не вопрос.
          window.location.href = "/login";
          return;
        }
        const user = (await res.json()) as { deleted_at?: string | null };
        if (!user.deleted_at) {
          // Аккаунт уже восстановлен (например, в другой вкладке).
          window.location.href = "/login";
          return;
        }
        if (!cancelled) setDaysLeft(graceDaysLeft(user.deleted_at));
      } catch {
        // Сеть недоступна — остаёмся на значении по умолчанию.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function restore() {
    setBusy(true);
    setStatus(null);
    try {
      const res = await apiFetch("/api/users/me/restore", { method: "POST" });
      if (!res) {
        setStatus({ text: "Не удалось восстановить аккаунт", ok: false });
        setBusy(false);
        return;
      }
      if (res.ok) {
        setStatus({ text: "Аккаунт восстановлен, перенаправляю...", ok: true });
        // Кнопку намеренно не разблокируем: страница сейчас сменится, а
        // повторный restore на восстановленном аккаунте вернул бы ошибку.
        setTimeout(() => {
          window.location.href = "/login";
        }, 800);
        return;
      }
      const err = (await res.json().catch(() => null)) as {
        detail?: string;
      } | null;
      setStatus({ text: err?.detail || "Ошибка восстановления", ok: false });
    } catch {
      setStatus({ text: "Не удалось восстановить аккаунт", ok: false });
    }
    setBusy(false);
  }

  // Выход перед уходом: иначе человек уносит на главную живую сессию
  // аккаунта, которым пользоваться нельзя, и следующий заход снова упрётся в
  // этот же экран. Общий `logoutAndLeave`, а не свой запрос: он стирает копию
  // заказов и говорит соседним вкладкам «вы вышли». Без этого открытый рядом
  // кабинет через час называл выход «сессия закончилась».
  function goHome() {
    void logoutAndLeave("/");
  }

  return (
    <div className="relative flex min-h-screen w-full flex-col justify-center items-center overflow-hidden">
      <div className="absolute inset-0 z-0 pointer-events-none overflow-hidden">
        <div className="absolute -top-[20%] -left-[10%] w-[70%] h-[70%] rounded-full bg-gradient-to-br from-amber-500/15 to-transparent blur-3xl opacity-40" />
        <div className="absolute top-[40%] -right-[10%] w-[60%] h-[60%] rounded-full bg-gradient-to-tl from-amber-500/10 to-transparent blur-3xl opacity-30" />
      </div>

      <div className="z-10 flex flex-col items-center text-center px-4 max-w-md">
        <div
          className="w-20 h-20 rounded-2xl bg-amber-50 border border-amber-100 flex items-center justify-center mb-6 shadow-lg"
          style={{ ["--tw-shadow-color" as string]: "rgba(245,158,11,0.1)" }}
        >
          <Icon name="person_off" className="text-amber-500" style={{ fontSize: 40 }} />
        </div>

        <h1 className="text-2xl font-black text-neutral-text dark:text-white mb-3 tracking-tight">
          Аккаунт отключён
        </h1>
        <p className="text-neutral-text-secondary dark:text-gray-400 text-sm leading-relaxed mb-8 max-w-sm">
          Ваш аккаунт был отключён из поисковой выдачи и будет удалён через{" "}
          <strong>{daysLeft}</strong> дней. В течение этого времени вы можете
          восстановить его.
        </p>

        <div className="flex flex-col sm:flex-row items-center gap-3 w-full sm:w-auto">
          <button
            type="button"
            onClick={restore}
            disabled={busy}
            className={`flex items-center justify-center gap-2 rounded-xl h-12 px-6 w-full sm:w-auto bg-primary hover:bg-primary-dark text-white text-sm font-bold shadow-lg shadow-primary/25 transition-all duration-base active:scale-[0.97] cursor-pointer${
              busy ? " opacity-70 pointer-events-none" : ""
            }`}
          >
            <Icon
              name="settings_backup_restore"
              className={busy ? "animate-spin" : undefined}
              style={{ fontSize: 20 }}
            />
            <span>{busy ? "Восстановление..." : "Восстановить аккаунт"}</span>
          </button>
          <button
            type="button"
            onClick={goHome}
            className="flex items-center justify-center gap-2 rounded-xl h-12 px-6 w-full sm:w-auto border border-neutral-border text-neutral-text-secondary hover:border-primary hover:text-primary text-sm font-semibold transition-all duration-base active:scale-[0.97] cursor-pointer bg-transparent"
          >
            <Icon name="home" style={{ fontSize: 20 }} />
            На главную
          </button>
        </div>

        {status ? (
          <p
            className={
              status.ok
                ? "text-xs text-green-600 mt-8 font-semibold"
                : "text-xs text-red-500 mt-8 font-semibold"
            }
          >
            {status.text}
          </p>
        ) : (
          <p className="text-[11px] text-neutral-text-secondary/50 mt-8" />
        )}
      </div>
    </div>
  );
}
