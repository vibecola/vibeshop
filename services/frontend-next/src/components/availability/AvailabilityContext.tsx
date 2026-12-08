"use client";

import { createContext, useCallback, useContext, useMemo, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { useToast } from "@/components/ui/Toast";
import {
  saveAvailability,
  type Availability,
  type AvailabilityStatus,
} from "@/lib/availability";

import { AvailabilityOptions } from "./AvailabilityOptions";

/**
 * Занятость мастера — одно состояние на весь кабинет.
 *
 * Статус виден в трёх местах сразу: метка в каркасе, плашка «Вы ещё
 * свободны?» над экраном и секция в профиле. Держи каждое своё состояние —
 * и после нажатия «Да, свободен» в плашке метка в сайдбаре осталась бы жёлтой
 * до перезагрузки. Поэтому состояние одно, здесь, а все три места его читают.
 *
 * Начальное значение приходит с сервера вместе с каркасом (гейт и так ходит
 * за `/api/specialists/me`), так что метка рисуется первым кадром, без
 * мигания.
 *
 * Шторка смены статуса тоже одна и живёт здесь, а не рядом с каждой меткой:
 * меток две (сайдбар и ящик «Ещё»), и ящик на телефоне стоит выше любой
 * шторки — открытая из него, она оказалась бы под ним. Метка шторку только
 * зовёт; ящик узнаёт об этом по `aria-haspopup` и закрывается сам.
 */

type Value = {
  availability: Availability;
  saving: boolean;
  /** Записать статус. Повтор того же статуса — подтверждение. */
  save: (status: AvailabilityStatus, busyUntil?: string | null) => Promise<boolean>;
  openSheet: () => void;
};

const AvailabilityContext = createContext<Value | null>(null);

/** `null` вне кабинета мастера: у эксперта и в админке занятости нет. */
export function useAvailability(): Value | null {
  return useContext(AvailabilityContext);
}

export function AvailabilityProvider({
  initial,
  children,
}: {
  /** Нет — провайдер прозрачен: эксперт или ответ старого api-server. */
  initial: Availability | null;
  children: React.ReactNode;
}) {
  if (!initial) return <>{children}</>;
  return <Provider initial={initial}>{children}</Provider>;
}

function Provider({ initial, children }: { initial: Availability; children: React.ReactNode }) {
  const toast = useToast();
  const [availability, setAvailability] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);

  const save = useCallback(
    async (status: AvailabilityStatus, busyUntil: string | null = null) => {
      setSaving(true);
      const result = await saveAvailability(status, busyUntil);
      setSaving(false);
      if (!result.ok) {
        // Экран не трогаем: он и так показывает то, что лежит на сервере.
        toast(result.error, "error");
        return false;
      }
      setAvailability(result.availability);
      return true;
    },
    [toast],
  );

  const openSheet = useCallback(() => setSheetOpen(true), []);

  const value = useMemo(
    () => ({ availability, saving, save, openSheet }),
    [availability, saving, save, openSheet],
  );

  return (
    <AvailabilityContext.Provider value={value}>
      {children}
      <BottomSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        title="Занятость"
        subtitle="Свободные мастера показываются клиентам первыми"
        footer={
          <button
            type="button"
            onClick={() => setSheetOpen(false)}
            className="h-12 w-full rounded-xl bg-primary text-[15px] font-bold text-white transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-blue-600"
          >
            Готово
          </button>
        }
      >
        <AvailabilityOptions stacked />
      </BottomSheet>
    </AvailabilityContext.Provider>
  );
}
