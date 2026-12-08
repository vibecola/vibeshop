"use client";

import { createContext, useContext } from "react";

import { CABINET_SCOPE, type AnalyticsScope } from "@/lib/analytics-scope";

/**
 * Область ссылок раздела аналитики — контекстом, а не пропом.
 *
 * Ссылки нужны глубоко внутри: строке таблицы товаров, врезке роликов, кнопке
 * «Все товары». Тянуть адрес через четыре уровня пропов значило бы менять
 * сигнатуры компонентов, которые про админку ничего не знают и знать не
 * должны.
 *
 * Значение по умолчанию — кабинет: его страницы провайдер не ставят вовсе, и
 * ставить не должны. Сам объект области живёт в `src/lib/analytics-scope.ts`,
 * потому что собирает его серверный компонент.
 */
const Ctx = createContext<AnalyticsScope>(CABINET_SCOPE);

export function AnalyticsScopeProvider({
  scope,
  children,
}: {
  scope: AnalyticsScope;
  children: React.ReactNode;
}) {
  return <Ctx.Provider value={scope}>{children}</Ctx.Provider>;
}

export function useAnalyticsScope(): AnalyticsScope {
  return useContext(Ctx);
}
