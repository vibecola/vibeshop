"use client";

import { Icon } from "@/components/icons";
import { OFFLINE_PAGES } from "@/lib/offline-pages";

import { NavLink } from "./NavLink";

/**
 * Экран вместо раздела, которому нужна сеть.
 *
 * Страница под ним не размонтирована (см. `CabinetChrome`), и «К заказам»
 * возвращает ровно к тому, что было открыто.
 *
 * Нижняя строка — обещание, а не украшение: пока этот экран на виду, кабинет
 * сам спрашивает сервер раз в несколько секунд (дозор в `useConnection`), и
 * первый же ответ открывает этот раздел без второго нажатия. Без такой строки
 * единственным выходом отсюда выглядела бы кнопка «К заказам», и человек
 * уходил бы с экрана ровно перед тем, как связь вернётся.
 */
export function NeedNetwork({ label }: { label: string }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center px-6 py-16 text-center">
      <Icon name="cloud_off" className="mb-4 text-[56px] text-gray-300" />
      <p className="mb-1 text-xs font-semibold uppercase tracking-wider text-[#94a3b8]">{label}</p>
      <p className="mb-1 font-semibold text-[#111418]">Этот раздел работает только с сетью</p>
      <p className="max-w-sm text-sm text-[#617589]">Заказы сохранены на телефоне и открываются без сети.</p>
      <NavLink href={OFFLINE_PAGES[0]} className="btn-secondary mt-4">
        К заказам
      </NavLink>
      <p className="mt-4 flex items-center gap-2 text-xs text-[#94a3b8]" role="status">
        <span className="size-1.5 shrink-0 animate-pulse rounded-full bg-[#94a3b8]" aria-hidden="true" />
        Проверяем связь. Раздел откроется сам, как только она появится
      </p>
    </div>
  );
}
