"use client";

import { ConfirmProvider } from "./ConfirmDialog";
import { ToastProvider } from "./Toast";

/**
 * Пара провайдеров, которую хочет любой экран кабинета: уведомления и
 * подтверждения. Отдельный компонент нужен потому, что страницы кабинета —
 * серверные, а провайдеры клиентские: серверная страница может отрендерить этот
 * один клиентский узел и оставить содержимое внутри серверным.
 */
export function UiProviders({ children }: { children: React.ReactNode }) {
  return (
    <ToastProvider>
      <ConfirmProvider>{children}</ConfirmProvider>
    </ToastProvider>
  );
}
