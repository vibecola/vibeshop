"use client";

import { createContext, useCallback, useContext, useEffect, useMemo } from "react";

import type { Company, Specialist, User } from "@/lib/session";
import { identifyVisitor, trackEvent } from "@/lib/umami";

/**
 * Кто открыл кабинет — контекст на всё поддерево, плюс идентификация в Umami.
 *
 * Это остаток auth-guard.js после переезда. Всё, что тот скрипт делал с
 * доступом (редиректы по роли, онбординг, удалённый аккаунт), теперь решается
 * на сервере в `src/lib/session.ts` — до первой отрисовки, а не после неё.
 * В браузере осталось ровно то, чего сервер сделать не может:
 *
 *   • `umami.identify` — трекер живёт только в браузере;
 *   • `track()` — обёртка над `trackEvent`, дописывающая в каждое событие
 *     роль и id компании/специалиста. В оригинале это была глобальная
 *     `window.__utrack`; глобальной ей быть больше незачем, а в виде хука она
 *     ещё и не может молча промахнуться мимо контекста.
 *
 * Событие `user-loaded`, которым auth-guard будил остальные скрипты страницы,
 * не портируется намеренно: слушать его было некому, кроме ванильных модулей,
 * а в React данные приходят пропсом сверху и приходят раньше.
 */

export type CabinetUserValue = {
  user: User;
  company: Company | null;
  specialist: Specialist | null;
  /** api-server не ответил: данные пустые не потому, что их нет. */
  offline: boolean;
  /** Событие Umami с автоматическим контекстом роли и кабинета. */
  track: (event: string, data?: Record<string, unknown>) => void;
};

const CabinetUserContext = createContext<CabinetUserValue | null>(null);

export function useCabinetUser(): CabinetUserValue {
  const value = useContext(CabinetUserContext);
  if (!value) throw new Error("useCabinetUser вызван вне <CabinetUserProvider>");
  return value;
}

const NO_TRACK: CabinetUserValue["track"] = () => {};

/**
 * `track` для экрана, общего кабинету и админке. В админке провайдера нет на
 * большинстве страниц, и `useCabinetUser` там бросает; событие же оттуда и не
 * нужно: команда в статистику не попадает (`TeamTrackingOff`).
 */
export function useTrack(): CabinetUserValue["track"] {
  return useContext(CabinetUserContext)?.track ?? NO_TRACK;
}

export function CabinetUserProvider({
  user,
  company = null,
  specialist = null,
  offline = false,
  children,
}: {
  user: User;
  company?: Company | null;
  specialist?: Specialist | null;
  offline?: boolean;
  children: React.ReactNode;
}) {
  // Контекст события: роль всегда, id — если кабинет известен. user_id
  // сознательно не отправляется: персональный идентификатор в трекере — это
  // то, что потом объясняешь в запросе на удаление данных.
  const identity = useMemo(() => {
    const data: Record<string, unknown> = { role: user.user_type };
    if (company?.id) data.company_id = company.id;
    if (specialist?.id) data.specialist_id = specialist.id;
    return data;
  }, [user.user_type, company?.id, specialist?.id]);

  // Админа здесь не опознаём: его браузер метит `TeamTrackingOff` в
  // `AdminShell`, и трекер в нём молчит. Провайдер в админке стоит лишь на
  // паре страниц с общим редактором, так что метить отсюда было бы поздно.
  const isTeam = user.user_type === "admin";

  useEffect(() => {
    if (!isTeam) identifyVisitor(identity);
  }, [isTeam, identity]);

  const track = useCallback(
    (event: string, data?: Record<string, unknown>) => {
      trackEvent(event, { ...identity, ...data });
    },
    [identity],
  );

  const value = useMemo<CabinetUserValue>(
    () => ({ user, company, specialist, offline, track }),
    [user, company, specialist, offline, track],
  );

  return <CabinetUserContext.Provider value={value}>{children}</CabinetUserContext.Provider>;
}
