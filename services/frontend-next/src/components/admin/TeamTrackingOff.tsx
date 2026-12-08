"use client";

import { useEffect } from "react";

import { disableTracking } from "@/lib/umami";

/**
 * Вход в админку выключает трекер в этом браузере: см. `disableTracking`.
 *
 * Отдельный компонент, а не строчка в оболочке: `AdminShell` серверный, а
 * пометка живёт в localStorage.
 */
export function TeamTrackingOff() {
  useEffect(() => disableTracking(), []);
  return null;
}
