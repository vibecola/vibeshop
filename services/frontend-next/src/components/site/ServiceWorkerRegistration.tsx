"use client";

import { useEffect } from "react";

import { SERVICE_WORKER_URL } from "@/lib/offline-pages";

/**
 * Регистрация воркера из кабинета.
 *
 * Публичная половина регистрирует его инлайновым скриптом в `PublicRuntime`,
 * но менеджер, который открывает сразу `/orders`, туда не заходит, и без этого
 * копии заказов у него не было бы вовсе. Здесь эффект, а не ещё один
 * инлайновый скрипт: кабинету не нужно успеть до гидратации, а каждый
 * инлайновый скрипт удлиняет снятие `'unsafe-inline'` из CSP.
 */
export function ServiceWorkerRegistration() {
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker.register(SERVICE_WORKER_URL).catch(() => undefined);
  }, []);
  return null;
}
