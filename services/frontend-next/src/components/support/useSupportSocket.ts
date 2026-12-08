"use client";

import { useEffect, useRef, useState } from "react";

import {
  subscribeSupportEvents,
  subscribeSupportStatus,
  supportSocketStatus,
  type SupportEvent,
  type SupportSocketStatus,
} from "@/lib/support-socket";

/**
 * Подписка на события живого чата.
 *
 * Обработчик держится в ref, а подписка ставится один раз. Иначе каждый рендер
 * страницы отписывался бы и подписывался заново, а подписка у нас считает
 * пользователей сокета: последний отписавшийся гасит соединение. То есть на
 * каждый набранный символ в поле ввода сокет закрывался бы и открывался.
 */
export function useSupportEvents(handler: (event: SupportEvent) => void): void {
  const ref = useRef(handler);
  ref.current = handler;

  useEffect(() => {
    return subscribeSupportEvents((event) => ref.current(event));
  }, []);
}

/**
 * Состояние соединения. Нужно двум вещам: плашке «нет связи» и резервному
 * опросу — пока сокет закрыт, данные тянутся раз в 30 секунд, пока открыт,
 * опрос выключен полностью.
 *
 * `epoch` растёт на каждом успешном открытии: по нему подписчики понимают, что
 * пора догнать пропущенное. Само по себе `state === "online"` для этого не
 * годится — после двух обрывов подряд состояние то же самое, а догонять надо
 * дважды.
 */
export function useSupportStatus(): SupportSocketStatus {
  const [status, setStatus] = useState<SupportSocketStatus>(() => supportSocketStatus());

  useEffect(() => {
    return subscribeSupportStatus(setStatus);
  }, []);

  return status;
}
