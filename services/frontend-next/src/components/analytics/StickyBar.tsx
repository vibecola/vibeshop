"use client";

import { useMainScrolled } from "@/components/cabinet/useMainScrolled";

/**
 * Сигнал «экран тронули» живёт в `components/cabinet/useMainScrolled`: полос,
 * которым он нужен, в кабинете уже четыре. Реэкспорт оставлен для экранов
 * аналитики, которые берут хук отсюда.
 */
export { useMainScrolled };

/**
 * Полоса управления экрана на телефоне — одна на два состояния.
 *
 * Пока экран не прокручен, это обычный ряд под заголовком; уехал заголовок —
 * та же полоса липнет к верху, получает размытие и границу. Двумя полосами
 * («обычная» и «липкая» отдельными блоками) это разъехалось бы на первой же
 * правке отступа, а на переходе между ними мигало бы подменой элемента.
 *
 * Та же полоса и та же механика стоят на экране товаров кабинета
 * (`app/products/ProductsClient.tsx`) — здесь она вынесена в компонент, потому
 * что в аналитике таких экранов сразу три: сводная, все товары, все ролики.
 *
 * На широком экране полосы нет вовсе: период и сортировка там стоят в шапке и
 * в карточке, и липнуть им незачем.
 */

export function StickyBar({ children }: { children: React.ReactNode }) {
  const scrolled = useMainScrolled();

  return (
    // `-mx-4` гасит отступ страницы: размытие и граница обязаны доходить до
    // краёв экрана, иначе под полосой видны две вертикальные щели, сквозь
    // которые уезжает содержимое.
    <div
      className={`sticky top-0 z-20 -mx-4 flex items-center gap-2 border-b px-4 py-2 transition-colors duration-base ease-out md:hidden ${
        scrolled
          ? "border-neutral-border bg-background-light/85 backdrop-blur-lg"
          : "border-transparent bg-background-light"
      }`}
    >
      {children}
    </div>
  );
}
