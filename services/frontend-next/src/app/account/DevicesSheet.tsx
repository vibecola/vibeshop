"use client";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import type { PushDevice } from "@/components/account/usePushNotifications";
import { enabledSince, lastDelivery } from "@/lib/push-notifications";

import { DeviceIcon } from "./DeviceIcon";

/**
 * Все устройства логина, куда приходят уведомления о заказах.
 *
 * Список нужен потому, что выход из аккаунта подписку не снимает (компании
 * выходят и входят по нескольку раз в день): телефон ушедшего сотрудника
 * перестаёт получать заказы только отсюда. Отключение сразу, без вопроса —
 * вернуть уведомления может само устройство, включив их у себя.
 *
 * Проверочное уведомление тоже здесь, у каждого устройства своё: строка
 * «Отправить проверочное» в карточке била только в текущее, а вопрос «доходит
 * ли до телефона менеджера» задают с компьютера.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  devices: PushDevice[];
  currentEndpoint: string | null;
  busy: boolean;
  onRemove: (id: number) => void;
  onTest: (id: number) => void;
};

const ACTION =
  "rounded-lg px-3 py-2 text-sm font-bold transition-colors duration-fast disabled:opacity-40";

export function DevicesSheet({ open, onClose, devices, currentEndpoint, busy, onRemove, onTest }: Props) {
  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Устройства"
      subtitle="Сюда приходят уведомления этого аккаунта"
    >
      {devices.length === 0 ? (
        <p className="px-1 py-6 text-center text-sm text-neutral-text-secondary">
          Уведомления не приходят ни на одно устройство
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {devices.map((device) => {
            const current = device.endpoint === currentEndpoint;
            return (
              <li key={device.id} className="rounded-xl border border-gray-200 bg-white p-3">
                <div className="flex items-start gap-3">
                  <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-[#f0f2f4] text-[20px] text-neutral-text">
                    <DeviceIcon platform={device.platform} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-2">
                      <span className="truncate text-[15px] font-bold text-neutral-text">{device.device}</span>
                      {current ? (
                        <span className="shrink-0 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-bold text-emerald-700">
                          Это устройство
                        </span>
                      ) : null}
                    </span>
                    <span className="mt-0.5 block text-xs text-neutral-text-secondary">
                      {[device.browser, enabledSince(device.created_at)].filter(Boolean).join(" · ")}
                    </span>
                    <span className="mt-0.5 block text-xs text-neutral-text-secondary">
                      {lastDelivery(device.last_success_at)}
                    </span>
                  </span>
                </div>
                {/* Кнопки под описанием, а не справа от него: с двумя кнопками
                    в строке названию устройства на телефоне не оставалось места. */}
                <div className="mt-2 flex justify-end gap-1">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onTest(device.id)}
                    className={`${ACTION} text-neutral-text active:bg-gray-100 md:hover:bg-gray-50`}
                  >
                    Проверить
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onRemove(device.id)}
                    className={`${ACTION} text-red-600 active:bg-red-50 md:hover:bg-red-50`}
                  >
                    Отключить
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </BottomSheet>
  );
}
