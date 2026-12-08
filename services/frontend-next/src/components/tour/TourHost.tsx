"use client";

import { useEffect, useState } from "react";

import { useTrack } from "@/components/cabinet/CabinetUserProvider";
import {
  fetchSeenTours,
  markTourSeen,
  markTourShown,
  settledTours,
  settleTour,
} from "@/lib/tour-progress";
import {
  pendingTours,
  stepsFor,
  TOUR_AT_PARAM,
  TOURS,
  type Tour,
  type TourAudience,
  type TourFeatures,
  type TourStep,
} from "@/lib/tours";

import { isPresent } from "./dom";
import { TourOverlay } from "./TourOverlay";

/**
 * Кто решает, показывать ли подсказку на этом экране.
 *
 * Стоит в каркасе кабинета, то есть на каждом экране, и почти всегда не
 * делает ничего: реестр подсказок сверяется с тем, что для аккаунта уже
 * решено на этом устройстве (`lib/tour-progress.ts`), и к серверу идёт только
 * ради подсказки, о которой устройство ещё не знает.
 *
 * Показ начинается не сразу, а через секунду после монтирования: экраны
 * кабинета первым кадром рисуют скелетон, и подсказка поверх него выглядела
 * бы как окно об ошибке. Не начинается вовсе, если на экране уже открыт
 * диалог (окно «войдите снова», шторка): два разговора разом это спор.
 *
 * Одна подсказка на загрузку экрана. Если накопились две, вторая покажется
 * на следующем переходе: две подряд читаются как «сколько ещё».
 *
 * `?tour=<id>` в адресе запускает подсказку заново, минуя отметки: так её
 * показывает страница «Что нового», так же её проверяют после правки.
 */

type Props = {
  audience: TourAudience;
  /** `null`, пока гейт отдал каркас без api-server: чужой id не запомнить. */
  userId: number | null;
  /** Текущий путь: подсказки привязаны к экранам. */
  current: string;
  /** Открытые аккаунту разделы: подсказка о закрытом не показывается и не отмечается решённой. */
  features?: TourFeatures;
};

const FORCED_PARAM = "tour";
/** Пауза перед показом: экрану надо дорисоваться. */
const SETTLE_MS = 1100;

function layoutNow(): "desktop" | "phone" {
  return window.matchMedia("(max-width: 767px)").matches ? "phone" : "desktop";
}

function dialogOpen(): boolean {
  return (
    document.querySelector('[role="dialog"][aria-modal="true"]:not([aria-hidden="true"])') !== null
  );
}

/** Убрать `?tour=` из адреса, чтобы перезагрузка не запускала показ снова. */
function forgetForcedParam(): void {
  const url = new URL(window.location.href);
  if (!url.searchParams.has(FORCED_PARAM)) return;
  url.searchParams.delete(FORCED_PARAM);
  url.searchParams.delete(TOUR_AT_PARAM);
  window.history.replaceState(window.history.state, "", url.toString());
}

export function TourHost({ audience, userId, current, features }: Props) {
  // Примитив в зависимостях: объект `features` новый на каждой отрисовке оболочки.
  const procurement = Boolean(features?.procurement);
  const [active, setActive] = useState<{
    tour: Tour;
    steps: TourStep[];
    forced: boolean;
    startIndex: number;
  } | null>(null);
  const track = useTrack();

  useEffect(() => {
    if (!userId) return;
    let cancelled = false;

    const params = new URLSearchParams(window.location.search);
    const forcedId = params.get(FORCED_PARAM);
    // Продолжение с другой страницы (`goTo`): шаг по метке цели.
    const forcedAt = params.get(TOUR_AT_PARAM);

    const pick = async (): Promise<{ tour: Tour; forced: boolean } | null> => {
      if (forcedId) {
        const tour = TOURS.find((item) => item.id === forcedId) ?? null;
        return tour ? { tour, forced: true } : null;
      }
      const now = new Date();
      const settled = settledTours(userId);
      // Сначала без сервера: если всё уже решено, спрашивать нечего.
      const open = { procurement };
      const local = pendingTours(TOURS, { audience, path: current, now, settled, features: open });
      if (local.length === 0) return null;
      const answer = await fetchSeenTours(userId);
      if (!answer) return null;
      for (const id of answer.seen) settled.add(id);
      const remote = pendingTours(TOURS, {
        audience,
        path: current,
        now,
        settled,
        accountCreatedAt: answer.accountCreatedAt,
        features: open,
      });
      // То, что отпало по дате создания аккаунта, решено навсегда: в
      // следующий раз к серверу за ним не пойдём.
      for (const tour of local) {
        if (!remote.includes(tour) && !answer.seen.has(tour.id)) settleTour(userId, tour.id);
      }
      return remote[0] ? { tour: remote[0], forced: false } : null;
    };

    void pick().then((picked) => {
      if (!picked || cancelled) return;
      window.setTimeout(
        () => {
          if (cancelled || document.hidden || dialogOpen()) return;
          const steps = stepsFor(picked.tour, { layout: layoutNow(), present: isPresent });
          if (steps.length === 0) return;
          if (picked.forced) forgetForcedParam();
          // Отметка сразу: подсказку, оборванную перезагрузкой, второй раз не показываем.
          // Повтор со страницы «Что нового» уже отмечен и отметок не трогает до конца.
          else markTourShown(userId, picked.tour.id);
          const at = picked.forced && forcedAt ? steps.findIndex((item) => item.target === forcedAt) : -1;
          setActive({ tour: picked.tour, steps, forced: picked.forced, startIndex: Math.max(at, 0) });
          track("tour_started", {
            tour: picked.tour.id,
            steps: steps.length,
            forced: picked.forced,
          });
        },
        picked.forced ? 300 : SETTLE_MS,
      );
    });

    return () => {
      cancelled = true;
    };
  }, [audience, current, track, userId, procurement]);

  if (!active || !userId) return null;

  return (
    <TourOverlay
      tour={active.tour}
      steps={active.steps}
      startIndex={active.startIndex}
      onFinish={(outcome, step) => {
        markTourSeen(userId, active.tour.id, outcome, step);
        track("tour_finished", { tour: active.tour.id, outcome, step, forced: active.forced });
        setActive(null);
      }}
    />
  );
}
