"use client";

import { useState } from "react";

import { useConnection } from "@/components/cabinet/useConnection";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { DateField } from "@/components/ui/DateField";
import {
  deliveryPresets,
  DELIVERY_EDITABLE_STATUSES,
  fmtDeliveryDate,
  patchOrder,
  PRE_CALL_STATUSES,
  type OrderDetail,
} from "@/lib/orders";

import { SectionCard } from "./ui";

/**
 * Срок доставки или самовывоза.
 *
 * Дата ориентировочная и только дата — без времени. Точное время сборщик всё
 * равно не знает, а поле, которое нечем заполнить честно, заполняют наугад.
 *
 * Правится только в сборке (`DELIVERY_EDITABLE_STATUSES`): до звонка сроков ещё
 * нет, после отгрузки они уже факт. На предзвонковых статусах карточка всё
 * равно видна и объясняет, что срок появится после разговора.
 */
export function DeliveryCard({
  order,
  onChanged,
}: {
  order: OrderDetail;
  onChanged: () => Promise<void>;
}) {
  const { unreachable: offline } = useConnection();
  const showToast = useToast();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(order.delivery_date ?? "");
  const [saving, setSaving] = useState(false);

  const isDelivery = order.type === "delivery";
  const canEdit = DELIVERY_EDITABLE_STATUSES.includes(order.status);
  const hasDate = !!order.delivery_date;
  const formatted = fmtDeliveryDate(order.delivery_date);
  const isPreCall = PRE_CALL_STATUSES.includes(order.status);

  const relCls =
    formatted && formatted.diffDays < 0
      ? "delivery-rel--past"
      : formatted && formatted.diffDays <= 1
        ? "delivery-rel--soon"
        : "";

  async function save() {
    setSaving(true);
    try {
      await patchOrder(order.id, { delivery_date: value || null });
      setEditing(false);
      await onChanged();
      showToast("Срок сохранён", "success");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Не удалось сохранить", "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <SectionCard
      className="mb-4"
      icon={isDelivery ? "local_shipping" : "storefront"}
      title={isDelivery ? "Доставка" : "Самовывоз"}
      actions={
        canEdit && !editing ? (
          <button
            type="button"
            className="btn-edit"
            disabled={offline}
            title={offline ? "Нужна сеть" : undefined}
            onClick={(e) => {
              e.stopPropagation();
              setValue(order.delivery_date ?? "");
              setEditing(true);
            }}
          >
            <Icon name="edit" className="text-[16px]" />
            {hasDate ? "Изменить" : "Указать срок"}
          </button>
        ) : null
      }
    >
      <div className="section-body">
        <div className="info-grid">
          {isDelivery ? (
            <div>
              <div className="info-label">Адрес</div>
              <div className="info-val">{order.delivery_address || "—"}</div>
            </div>
          ) : null}

          <div>
            <div className="info-label">
              {isDelivery ? "Ожидаемая дата отправки" : "Готов к самовывозу"}
            </div>

            {editing && canEdit ? (
              <div className="delivery-editor">
                <div className="delivery-editor-row">
                  <Icon name="event" className="delivery-editor-icon" />
                  <DateField
                    tone="bare"
                    format="long"
                    value={value}
                    onChange={setValue}
                    ariaLabel={isDelivery ? "Ожидаемая дата отправки" : "Готов к самовывозу"}
                    className="delivery-date-input"
                    wrapperClassName="min-w-0 flex-1"
                  />
                  {value ? (
                    <button
                      type="button"
                      className="delivery-clear"
                      title="Очистить"
                      onClick={() => setValue("")}
                    >
                      <Icon name="close" />
                    </button>
                  ) : null}
                </div>
                <div className="delivery-presets">
                  {deliveryPresets().map((preset) => (
                    <button
                      type="button"
                      key={preset.iso}
                      className={`delivery-preset ${value === preset.iso ? "is-active" : ""}`}
                      onClick={() => setValue(preset.iso)}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
                <div className="delivery-editor-hint">
                  <Icon name="info" />
                  <span>
                    Дата примерная — точное время не требуется. Клиент увидит ориентир.
                  </span>
                </div>
                <div className="mt-3 flex justify-end gap-2">
                  <button
                    type="button"
                    className="btn-quiet"
                    onClick={() => setEditing(false)}
                  >
                    Отмена
                  </button>
                  <button
                    type="button"
                    className="btn-primary btn-sm"
                    disabled={saving || offline}
                    onClick={() => void save()}
                  >
                    Сохранить
                  </button>
                </div>
              </div>
            ) : formatted ? (
              <div className="delivery-date-display">
                <Icon name="event" />
                <span className="delivery-date-text">{formatted.pretty}</span>
                <span className={`delivery-rel ${relCls}`}>{formatted.rel}</span>
              </div>
            ) : (
              <div
                className={`delivery-date-display ${
                  isPreCall ? "delivery-date-display--hint" : "delivery-date-display--empty"
                }`}
              >
                <Icon name={isPreCall ? "phone_in_talk" : "event_busy"} />
                <span>
                  {isPreCall ? "Срок можно указать после звонка клиенту" : "не указано"}
                </span>
              </div>
            )}
          </div>
        </div>
      </div>
    </SectionCard>
  );
}
