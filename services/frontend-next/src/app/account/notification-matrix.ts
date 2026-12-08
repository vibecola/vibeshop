"use client";

import { useState } from "react";

import { useToast } from "@/components/ui/Toast";
import { authedFetch } from "@/lib/auth-client";

/**
 * Матрица уведомлений аккаунта: событие × канал (`/api/users/me/notification-settings`).
 *
 * Какие события показывать, решает сервер по роли (компании — заказ и
 * комплектация, дизайнеру — предложения). Он же отдаёт подписи событий:
 * второй набор формулировок здесь разошёлся бы с первым на новом событии.
 * Отсутствие ячейки сервер уже превратил в значение по умолчанию.
 */

export type NotificationChannel = "email" | "push";

export type NotificationEventState = {
  event: string;
  title: string;
  push: boolean;
  email: boolean;
};

export type NotificationMatrix = {
  events: NotificationEventState[];
  devices_count: number;
  push_available: boolean;
};

/** Что событие значит для человека: одна строка под названием. */
export const EVENT_HINTS: Record<string, string> = {
  new_order: "Состав и сумма сразу после заказа. Телефон покупателя виден в кабинете.",
  procurement_new_request: "Дизайнер ищет товары из категорий, где у вас есть каталог",
  procurement_won: "Пора звонить дизайнеру и договариваться о поставке",
  procurement_new_offer: "Компания прислала товары и цены по вашей заявке",
};

/** Слова для подтверждения: «Письма о новых заказах включены». */
const EVENT_SUBJECTS: Record<string, string> = {
  new_order: "о новых заказах",
  procurement_new_request: "о новых заявках",
  procurement_won: "о выбранных предложениях",
  procurement_new_offer: "о новых предложениях",
};

export function useNotificationMatrix(initial: NotificationMatrix | null) {
  const toast = useToast();
  const [matrix, setMatrix] = useState(initial);
  const [saving, setSaving] = useState<string | null>(null);

  function apply(event: string, channel: NotificationChannel, enabled: boolean) {
    setMatrix((current) =>
      current
        ? {
            ...current,
            events: current.events.map((e) => (e.event === event ? { ...e, [channel]: enabled } : e)),
          }
        : current,
    );
  }

  async function set(event: string, channel: NotificationChannel, enabled: boolean) {
    apply(event, channel, enabled);
    setSaving(`${event}:${channel}`);
    try {
      const response = await authedFetch("/api/users/me/notification-settings", {
        method: "PUT",
        json: { event, channel, enabled },
      });
      if (!response?.ok) {
        // Откат: тумблер не должен показывать состояние, которого нет на сервере.
        apply(event, channel, !enabled);
        toast("Не удалось сохранить настройку", "error");
        return;
      }
      const what = channel === "email" ? "Письма" : "Уведомления";
      const subject = EVENT_SUBJECTS[event] ?? "";
      toast(`${what} ${subject} ${enabled ? "включены" : "отключены"}`.replace(/\s+/g, " "));
    } finally {
      setSaving(null);
    }
  }

  return {
    events: matrix?.events ?? null,
    /** Сколько устройств подключено по данным сервера на момент загрузки страницы. */
    devicesCount: matrix?.devices_count ?? 0,
    isSaving: (event: string, channel: NotificationChannel) => saving === `${event}:${channel}`,
    set,
  };
}

export type NotificationMatrixState = ReturnType<typeof useNotificationMatrix>;
