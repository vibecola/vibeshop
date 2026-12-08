"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useSupportEvents, useSupportStatus } from "@/components/support/useSupportSocket";

/**
 * Экран комплектации перечитывает себя сам: сокет несёт только сигнал, данные идут
 * по REST.
 *
 * `onSignal` получает `request_id` из события, а на новое соединение `null`:
 * пропущенные за обрыв сигналы не восстановить, экран догоняет чтением. Первое
 * соединение не считается, экран только что загрузился.
 */
export function useProcurementSignals(onSignal: (requestId: number | null) => void): void {
  const handler = useRef(onSignal);
  handler.current = onSignal;

  useSupportEvents((event) => {
    if (!event.event.startsWith("procurement.")) return;
    const id = event.data.request_id;
    handler.current(typeof id === "number" ? id : null);
  });

  const { state, epoch } = useSupportStatus();
  const seenEpoch = useRef(epoch);
  useEffect(() => {
    if (state !== "online" || seenEpoch.current === epoch) return;
    const first = seenEpoch.current === 0;
    seenEpoch.current = epoch;
    if (!first) handler.current(null);
  }, [state, epoch]);
}

/**
 * Запасной опрос, пока нейросеть определяет категорию: сокет мог лежать, а
 * «Определяем категорию» без единого сигнала висело бы вечно. В скрытой вкладке
 * молчит.
 */
const PENDING_POLL_MS = 5_000;

export function usePendingPoll(active: boolean, reload: () => void): void {
  const handler = useRef(reload);
  handler.current = reload;
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => {
      if (!document.hidden) handler.current();
    }, PENDING_POLL_MS);
    return () => clearInterval(timer);
  }, [active]);
}

/** Сколько держится «печатает…», если следующего сигнала не пришло (как у чата поддержки). */
const TYPING_TTL_MS = 3_000;

/**
 * «Собеседник печатает» в ветке заявки. `peer` — чью печать показываем: дизайнеру —
 * `company`, компании — `designer`. `clear` зовут, когда пришло его сообщение: точки
 * не должны висеть под только что появившейся репликой.
 */
export function useThreadTyping(
  requestId: number | null,
  companyId: number | null,
  peer: "designer" | "company",
): { typing: boolean; clear: () => void } {
  const [typing, setTyping] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clear = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    setTyping(false);
  }, []);

  useSupportEvents((event) => {
    if (event.event !== "procurement.typing") return;
    const { request_id, company_id, role } = event.data;
    if (request_id !== requestId || company_id !== companyId || role !== peer) return;
    setTyping(true);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setTyping(false), TYPING_TTL_MS);
  });

  // Другая ветка — другой собеседник: чужие точки не переносятся.
  useEffect(() => clear, [requestId, companyId, clear]);

  return { typing, clear };
}
