"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useSupportEvents, useSupportStatus } from "@/components/support/useSupportSocket";
import { apiFetch } from "@/lib/auth-client";

/**
 * Бейдж непрочитанных обращений в поддержку — общий для обоих кабинетов и
 * админки.
 *
 * Считает его сервер и присылает событием `unread.changed`. Раньше здесь стоял
 * `setInterval` на 30 секунд, и это было единственным способом узнать про
 * ответ: у бейджа получалась своя правда, отстающая на полминуты от экрана
 * поддержки, открытого в соседней вкладке. Опрос остался ровно на то время,
 * пока сокет закрыт.
 *
 * Сам хук ничего не вычисляет: число приходит готовым. Считать непрочитанное на
 * клиенте нельзя в принципе — оно зависит от позиции чтения В БАЗЕ, своей у
 * каждого читателя.
 *
 * Ошибки глотаются молча, как в оригинале: счётчик — украшение, и плашка «не
 * удалось загрузить непрочитанные» пугала бы сильнее, чем его отсутствие.
 */

/** Резервный опрос — только пока сокет закрыт. При открытом его нет вовсе. */
const FALLBACK_POLL_MS = 30_000;

/**
 * Ручка счётчика у кабинета и у админки разная: кабинет считает непрочитанное
 * в своих обращениях, админка — в новых и своих. Адрес поэтому параметр, а не
 * константа: одна ручка на оба места вернула бы админу его собственные
 * обращения, которых у него нет, то есть вечный ноль.
 */
// Последнее известное число по ручке: меню монтируется на каждом переходе, и бейдж
// с нуля мигал до ответа сервера (как у комплектации, `useProcurementUnread`).
const lastUnread = new Map<string, number>();

export function useUnreadSupport(
  path = "/api/support/unread-count",
): { unread: number; refresh: () => void } {
  const [unread, setUnreadState] = useState(() => lastUnread.get(path) ?? 0);
  const setUnread = useCallback(
    (count: number) => {
      lastUnread.set(path, count);
      setUnreadState(count);
    },
    [path],
  );
  const status = useSupportStatus();

  // Через `apiFetch`, а не сырым `fetch`: он один на приложение умеет обновить
  // токен на 401, и делает это под локом, общим со второй половиной сайта. Со
  // своим `fetch` этот запрос был единственным местом, которое после часа на
  // открытой вкладке молча упиралось в 401 и не пыталось ничего с этим сделать
  // — бейдж просто застывал.
  const load = useCallback(async (): Promise<number | null> => {
    const response = await apiFetch(path);
    if (!response || !response.ok) return null;
    const data = (await response.json().catch(() => null)) as { count?: number } | null;
    return data?.count ?? 0;
  }, [path]);

  // Номер последнего события. Ответ на запрос, ушедший ДО события, несёт
  // число старше события и затёр бы его: подъём сокета спрашивает счётчик, и
  // `unread.changed`, прилетевшее, пока ответ в пути, пропадало — бейдж
  // показывал снимок, которому уже не соответствовал сервер.
  const eventSeq = useRef(0);

  const refresh = useCallback(() => {
    const seqAtRequest = eventSeq.current;
    void load().then((count) => {
      if (count !== null && eventSeq.current === seqAtRequest) setUnread(count);
    });
  }, [load, setUnread]);

  // Один запрос на каждое подключение — контракт называет его прямо: событие
  // приходит на изменение, а стартовое значение взять неоткуда. `epoch` в
  // зависимостях, а не `state`: после двух обрывов подряд состояние то же
  // самое, а спросить надо оба раза.
  useEffect(() => {
    if (status.state !== "online") return;
    refresh();
  }, [status.epoch, status.state, refresh]);

  // Первый кадр: сокет мог ещё не подняться (или не подняться вовсе), а число
  // нужно сразу.
  useEffect(() => {
    refresh();
  }, [refresh]);

  useSupportEvents((event) => {
    if (event.event !== "unread.changed") return;
    const count = event.data.count as number | undefined;
    if (typeof count !== "number") return;
    eventSeq.current += 1;
    setUnread(count);
  });

  useEffect(() => {
    if (status.state === "online") return;
    const timer = setInterval(refresh, FALLBACK_POLL_MS);
    return () => clearInterval(timer);
  }, [status.state, refresh]);

  return { unread, refresh };
}
