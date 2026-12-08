"use client";

import { useState } from "react";

import { usePushNotifications } from "@/components/account/usePushNotifications";
import { Section, SectionHead, Toggle } from "@/components/cabinet/sections";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { supportMessage } from "@/lib/push-notifications";

import { DevicesSheet } from "./DevicesSheet";
import { EVENT_HINTS, type NotificationMatrixState } from "./notification-matrix";
import { RowDivider, RowNote, RowValue, Rows, SettingRow } from "./rows";

/**
 * Уведомления аккаунта одной карточкой: куда и о чём.
 *
 * Раньше было две — «Письма на почту» и «Уведомления», и три события стояли в
 * каждой со своим тумблером. Человек, пришедший выключить письма о заявках,
 * видел два одинаковых списка и не понимал, чем второй отличается от первого;
 * а то, что заказы могут приходить на телефон, было спрятано во второй
 * карточке под списком, до которого на телефоне ещё надо долистать.
 *
 * Теперь сверху «куда»: почта и это устройство. Под ними «о чём»: событие в
 * строке, два тумблера в колонках «Почта» и «Телефон». Настройка события —
 * одна на аккаунт для обоих каналов (письма идут на адрес логина, уведомления
 * на все подключённые устройства), поэтому и тумблеры стоят в одной строке.
 *
 * Колонка «Телефон» приглушена, пока ни одно устройство не подключено, но не
 * заперта: настройка действует на все устройства аккаунта, и выставить её до
 * подключения можно. Заперта только колонка «Почта» без адреса: писать некуда.
 *
 * Внизу то, что нужно редко: список устройств со шторкой, где каждому можно
 * послать проверочное и где чужой телефон можно отключить.
 */

type Props = {
  matrix: NotificationMatrixState;
  /** Без привязанной почты письма слать некуда. */
  hasEmail: boolean;
  onInstallHelp: () => void;
};

// Ширина подписи равна ширине тумблера под ней (`w-11`), поэтому без капители:
// «ТЕЛЕФОН» в разрядку шире 44px и вылезал за правый край переключателя.
const COLUMN = "w-11 text-center text-[11px] font-bold text-neutral-text-secondary";

export function NotificationsCard({ matrix, hasEmail, onInstallHelp }: Props) {
  const toast = useToast();
  const push = usePushNotifications();
  const [devicesOpen, setDevicesOpen] = useState(false);
  const { state, busy, thisDevice } = push;
  const { events } = matrix;

  async function toggleDevice(next: boolean) {
    const result = next ? await push.enable() : await push.disable();
    if (result.ok) {
      toast(next ? "Уведомления на этом устройстве включены" : "Уведомления на этом устройстве отключены");
    } else {
      toast(result.message, "error");
    }
  }

  async function sendTest(id: number) {
    const result = await push.sendTest(id);
    if (result.ok) toast("Проверочное уведомление отправлено");
    else toast(result.message, "error");
  }

  async function remove(id: number) {
    const result = await push.removeDevice(id);
    if (result.ok) toast("Устройство отключено");
    else toast(result.message, "error");
  }

  const ready = state.status === "ready";
  const message = ready ? supportMessage(state.support) : null;
  const canToggle = ready && state.support.kind === "ready";
  const devicesCount = ready ? state.devices.length : null;
  // Пока список не пришёл, судим по числу с сервера: иначе колонка моргнёт.
  const noDevices = devicesCount === null ? matrix.devicesCount === 0 : devicesCount === 0;

  return (
    <Section>
      <SectionHead
        glyph={<Icon name="notifications" className="text-[21px]" />}
        tone="green"
        title="Уведомления"
        sub="Письма на почту и сообщения на экране телефона"
      />

      <Rows>
        <SettingRow
          label="Почта"
          hint={hasEmail ? "Общая для всех, кто входит в аккаунт" : "Сначала укажите почту выше"}
          right={
            hasEmail ? (
              <span className="shrink-0 rounded-full border border-emerald-100 bg-emerald-50 px-2.5 py-0.5 text-xs font-bold text-emerald-700">
                Подключена
              </span>
            ) : (
              <span className="shrink-0 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-bold text-amber-700">
                Не указана
              </span>
            )
          }
        />

        <RowDivider />
        {state.status === "unavailable" ? (
          <RowNote tone="gray">Уведомления на устройства временно недоступны</RowNote>
        ) : (
          <>
            <SettingRow
              label="Это устройство"
              hint={state.status === "loading" ? "Проверяем…" : "Сообщение на экране, даже когда кабинет закрыт"}
              muted={!canToggle || busy}
              right={
                <Toggle
                  checked={thisDevice !== null}
                  onChange={(next) => void toggleDevice(next)}
                  disabled={!canToggle || busy}
                  label="Уведомления на этом устройстве"
                  color="green"
                />
              }
            />
            {message ? <RowNote>{message}</RowNote> : null}
            {/* Объяснение «только с экрана „Домой“» без способа туда попасть
                оставляло человека искать его самому. Шторка одна на страницу и
                живёт в `AccountClient`: её же открывает карточка «Приложение». */}
            {ready && state.support.kind === "ios-install" ? (
              <SettingRow label="Как установить" hint="Шаги для вашего браузера" onClick={onInstallHelp} />
            ) : null}
            {/* Единственное место, где сказано, зачем это включать: заказы и
                заявки с сайта приходят сюда так же, как сообщения в мессенджере. */}
            {canToggle && !thisDevice ? (
              <RowNote tone="gray">
                Включите, чтобы заказы и заявки с сайта приходили на этот телефон, как сообщения в мессенджере.
              </RowNote>
            ) : null}
          </>
        )}

        <RowDivider />
        {events === null ? (
          <RowNote tone="gray">Настройки уведомлений временно недоступны</RowNote>
        ) : (
          <>
            {/* Подписи колонок стоят над тумблерами, выровненные по их ширине:
                без них два одинаковых переключателя в строке ничем не отличаются. */}
            <div className="flex justify-end gap-2 px-2 pb-1 pt-2" aria-hidden>
              <span className={COLUMN}>Почта</span>
              <span className={COLUMN}>Телефон</span>
            </div>
            {events.map((e, index) => {
              const savingEmail = matrix.isSaving(e.event, "email");
              const savingPush = matrix.isSaving(e.event, "push");
              return (
                <div key={e.event}>
                  {index > 0 ? <RowDivider /> : null}
                  <SettingRow
                    label={e.title}
                    hint={EVENT_HINTS[e.event]}
                    wrap
                    right={
                      <span className="flex shrink-0 gap-2">
                        <span className={!hasEmail || savingEmail ? "opacity-40" : ""}>
                          <Toggle
                            checked={e.email}
                            onChange={(next) => void matrix.set(e.event, "email", next)}
                            disabled={!hasEmail || savingEmail}
                            label={`Письма: ${e.title}`}
                            color="green"
                          />
                        </span>
                        <span className={noDevices || savingPush ? "opacity-40" : ""}>
                          <Toggle
                            checked={e.push}
                            onChange={(next) => void matrix.set(e.event, "push", next)}
                            disabled={savingPush}
                            label={`На телефон: ${e.title}`}
                            color="green"
                          />
                        </span>
                      </span>
                    }
                  />
                </div>
              );
            })}
          </>
        )}

        {ready ? (
          <>
            <RowDivider />
            <SettingRow
              label="Устройства"
              hint={devicesCount === 0 ? "Нет подключённых" : "Где включены, проверить доставку"}
              value={devicesCount ? <RowValue tone="ink">{devicesCount}</RowValue> : undefined}
              onClick={() => setDevicesOpen(true)}
            />
          </>
        ) : null}
      </Rows>

      {ready ? (
        <DevicesSheet
          open={devicesOpen}
          onClose={() => setDevicesOpen(false)}
          devices={state.devices}
          currentEndpoint={state.currentEndpoint}
          busy={busy}
          onRemove={(id) => void remove(id)}
          onTest={(id) => void sendTest(id)}
        />
      ) : null}
    </Section>
  );
}
