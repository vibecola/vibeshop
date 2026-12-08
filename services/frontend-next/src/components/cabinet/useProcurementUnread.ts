"use client";

import { useCallback, useEffect, useState } from "react";

import { useSupportEvents, useSupportStatus } from "@/components/support/useSupportSocket";
import { apiFetch } from "@/lib/auth-client";

/**
 * Бейдж комплектации: у дизайнера новые предложения, у компании новые заявки, и
 * ручка счётчика у сторон своя (`PROCUREMENT_COUNT_PATH`). Образец `useUnreadSupport`, но число сервер
 * не присылает. Сокет несёт только сигнал, поэтому на каждый `procurement.*` и на
 * новое соединение счётчик перечитывается. Открытая заявка гасит «новые» чтением,
 * и сигнала об этом нет: экран заявки зовёт `announceProcurementRead`.
 *
 * Ошибки глотаются молча, как у поддержки: счётчик не повод для плашки.
 */

const FALLBACK_POLL_MS = 30_000;
const COMPANY_POLL_MS = 60_000;
const READ_EVENT = "buildshop:procurement-read";

export function announceProcurementRead() {
  window.dispatchEvent(new Event(READ_EVENT));
}

/**
 * Последнее известное число по ручке, на всю жизнь вкладки. Меню монтируется заново на
 * каждом переходе между разделами, и счётчик с нуля мигал: 0, потом ответ сервера.
 * Теперь новое меню сразу показывает прежнее число, а ответ его только уточняет.
 */
const lastCount = new Map<string, number>();

export const PROCUREMENT_COUNT_PATH = {
  designer: "/api/procurement/new-count",
  company: "/api/procurement/company/requests/new-count",
} as const;

/** `path` — ручка счётчика; `null`, когда пункта комплектации в меню нет. */
export function useProcurementUnread(path: string | null): number {
  const enabled = path !== null;
  const [count, setCount] = useState(() => (path ? (lastCount.get(path) ?? 0) : 0));
  const status = useSupportStatus();

  const refresh = useCallback(() => {
    if (!path) return;
    void apiFetch(path).then(async (response) => {
      if (!response || !response.ok) return;
      const data = (await response.json().catch(() => null)) as { count?: number } | null;
      const next = data?.count ?? 0;
      lastCount.set(path, next);
      setCount(next);
    });
  }, [path]);

  useEffect(() => {
    refresh();
    window.addEventListener(READ_EVENT, refresh);
    return () => window.removeEventListener(READ_EVENT, refresh);
  }, [refresh]);

  useEffect(() => {
    if (status.state === "online") refresh();
  }, [status.epoch, status.state, refresh]);

  useSupportEvents((event) => {
    if (event.event.startsWith("procurement.")) refresh();
  });

  useEffect(() => {
    if (!enabled) return;
    if (path === PROCUREMENT_COUNT_PATH.company) {
      window.addEventListener("focus", refresh);
      const timer = window.setInterval(refresh, COMPANY_POLL_MS);
      return () => {
        window.removeEventListener("focus", refresh);
        window.clearInterval(timer);
      };
    }
    if (status.state === "online") return;
    const timer = setInterval(refresh, FALLBACK_POLL_MS);
    return () => clearInterval(timer);
  }, [enabled, path, status.state, refresh]);

  return count;
}
