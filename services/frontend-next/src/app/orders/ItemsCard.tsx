"use client";

import { useEffect, useRef, useState } from "react";

import { useConnection } from "@/components/cabinet/useConnection";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import {
  deleteOrderItem,
  EDITABLE_ITEMS_STATUSES,
  fmtMoney,
  fmtQty,
  patchOrderItem,
  pluralize,
  toNum,
  type OrderDetail,
  type OrderItem,
} from "@/lib/orders";
import { orderPromoLine, struckUnitPrice } from "@/lib/order-promo";

import { BottomSheet } from "@/components/cabinet/BottomSheet";

import { ProductPicker } from "./ProductPicker";
import { SectionCard } from "./ui";
import { usePhone } from "./useNarrow";

/**
 * Состав заказа: список позиций, правка количества и удаление.
 *
 * Править можно только пока заказ не закрыт (`EDITABLE_ITEMS_STATUSES`).
 * У нового заказа состав заблокирован до принятия — и об этом прямо написано
 * под таблицей: иначе отсутствие кнопок читается как поломка.
 *
 * Последнюю позицию удалить нельзя. Заказ без позиций это не пустой заказ, а
 * отмена, и делается она через звонок с причиной.
 */
export function ItemsCard({
  order,
  onChanged,
}: {
  order: OrderDetail;
  onChanged: () => Promise<void>;
}) {
  const { unreachable: offline } = useConnection();
  const [pickerOpen, setPickerOpen] = useState(false);
  // Позиция держится и после ответа: шторка уезжает вниз переходом, и стереть
  // её текст в момент нажатия значило бы показать пустую рамку на весь уход.
  const [removing, setRemoving] = useState<OrderItem | null>(null);
  const [removeOpen, setRemoveOpen] = useState(false);
  const phone = usePhone();

  const editable = EDITABLE_ITEMS_STATUSES.includes(order.status);
  const items = order.items ?? [];
  const count = items.length;
  const promo = orderPromoLine(order);

  /*
   * Кнопка одна, а место у неё разное: на широком экране она стоит в шапке
   * карточки, на телефоне — строкой во всю ширину над «Итого». В шапке на
   * 390 pt ей просто нет места: значок, заголовок, счётчик и она сама на
   * 25 px шире строки, и переносился при этом счётчик — «1» на одной строке,
   * «позиция» на следующей. Двумя кнопками это не делается: разъехавшись, они
   * дали бы на телефоне не то действие, что на широком экране.
   */
  const addButton = editable ? (
    <button
      type="button"
      className={phone ? "item-add-row" : "btn-edit"}
      disabled={offline}
      title={offline ? "Нужна сеть" : undefined}
      onClick={(e) => {
        e.stopPropagation();
        setPickerOpen(true);
      }}
    >
      <Icon name="add" className={phone ? "text-[18px]" : "text-[16px]"} />
      {phone ? "Добавить товар" : "Добавить"}
    </button>
  ) : null;

  return (
    <>
      <SectionCard
        className="mb-4"
        icon="inventory_2"
        title="Состав заказа"
        sub={`${count} ${pluralize(count, "позиция", "позиции", "позиций")}`}
        actions={phone ? null : addButton}
      >
        <div className="section-table">
          {items.map((item) => (
            <ItemRow
              key={item.id}
              item={item}
              order={order}
              editable={editable}
              canRemove={count > 1}
              onChanged={onChanged}
              onRemove={() => {
                setRemoving(item);
                setRemoveOpen(true);
              }}
            />
          ))}
        </div>

        {phone ? addButton : null}

        {order.status === "new" ? (
          <div className="item-locked-hint">
            <Icon name="lock" />
            Изменение состава доступно после принятия заказа
          </div>
        ) : null}

        {promo ? (
          <div className="item-promo-row">
            <span>{promo.label}</span>
            <span className="val">−{fmtMoney(promo.amount)}</span>
          </div>
        ) : null}

        <div className="item-total-row">
          <span className="text-[#617589]">Итого к оплате</span>
          <span className="val">{fmtMoney(order.total_amount)}</span>
        </div>
      </SectionCard>

      {/* Обе шторки стоят всегда, а не по условию: закрытая шторка уезжает вниз
          переходом, и жест доводит её до края сам — размонтирование обрубило бы
          движение на полпути. Запросы внутри сторожит `open`. */}
      <ProductPicker
        open={pickerOpen}
        order={order}
        onChanged={onChanged}
        onClose={() => setPickerOpen(false)}
      />

      <RemoveItemSheet
        open={removeOpen}
        orderId={order.id}
        item={removing}
        onChanged={onChanged}
        onClose={() => setRemoveOpen(false)}
      />
    </>
  );
}

function ItemRow({
  item,
  order,
  editable,
  canRemove,
  onChanged,
  onRemove,
}: {
  item: OrderItem;
  order: OrderDetail;
  editable: boolean;
  canRemove: boolean;
  onChanged: () => Promise<void>;
  onRemove: () => void;
}) {
  const { unreachable: offline } = useConnection();
  const showToast = useToast();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(String(toNum(item.quantity) ?? 1));
  const [saving, setSaving] = useState(false);
  const [thumbFailed, setThumbFailed] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const snapshot = item.product_snapshot ?? {};
  const unit = (snapshot.unit || "шт").toLowerCase().replace(/\.$/, "");
  const current = toNum(item.quantity) ?? 0;
  // Цена до промокода из снимка: позиция куплена со скидкой БЛАГО.
  const struck = struckUnitPrice(item);

  useEffect(() => {
    if (editing) {
      inputRef.current?.focus();
      inputRef.current?.select();
    }
  }, [editing]);

  async function save() {
    const next = Number.parseInt(value, 10);
    if (!Number.isFinite(next) || next < 1) {
      showToast("Количество должно быть ≥ 1", "error");
      return;
    }
    if (next === current) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      await patchOrderItem(order.id, item.id, { quantity: String(next) });
      setEditing(false);
      await onChanged();
      showToast("Количество изменено", "success");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Не удалось изменить", "error");
    } finally {
      setSaving(false);
    }
  }

  function cancel() {
    setValue(String(current));
    setEditing(false);
  }

  return (
    <div className="item-row">
      <div className="item-thumb">
        {/* Без сети и без копии картинка не приедет: заглушка вместо значка
            битой картинки. */}
        {snapshot.avatar_url && !thumbFailed ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={snapshot.avatar_url} alt="" loading="lazy" onError={() => setThumbFailed(true)} />
        ) : (
          <Icon name="image" className="text-[24px]" />
        )}
      </div>

      <div className="item-main min-w-0 flex-1">
        <div className="item-name truncate">{snapshot.name || "—"}</div>
        <div className="item-sku">SKU · {snapshot.sku || "—"}</div>
      </div>

      <div className="item-qty-cell">
        {editing && editable ? (
          <div className="qty-editor">
            <button
              type="button"
              className="qty-step"
              disabled={(Number.parseInt(value, 10) || 0) <= 1}
              onClick={() => setValue(String(Math.max(1, (Number.parseInt(value, 10) || 0) - 1)))}
            >
              <Icon name="remove" className="text-[18px]" />
            </button>
            <input
              ref={inputRef}
              className="qty-input"
              type="number"
              min={1}
              step={1}
              value={value}
              onChange={(e) => setValue(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void save();
                } else if (e.key === "Escape") {
                  e.preventDefault();
                  cancel();
                }
              }}
            />
            <button
              type="button"
              className="qty-step"
              onClick={() => setValue(String((Number.parseInt(value, 10) || 0) + 1))}
            >
              <Icon name="add" className="text-[18px]" />
            </button>
            <span className="qty-unit">{unit}</span>
          </div>
        ) : (
          <div className="qty-display">
            {fmtQty(item.quantity)}
            <span className="qty-unit-inline">{unit}</span>
          </div>
        )}
      </div>

      <div className="item-price">
        ×{" "}
        {struck !== null ? <s className="item-price-before">{fmtMoney(struck)}</s> : null}
        {fmtMoney(item.unit_price)}
      </div>
      <div className="item-total">{fmtMoney(item.line_total)}</div>

      {editable ? (
        <div className="item-controls">
          {editing ? (
            <>
              <button
                type="button"
                className="btn-icon btn-icon-success"
                title="Сохранить" aria-label="Сохранить"
                disabled={saving || offline}
                onClick={() => void save()}
              >
                <Icon name="check" className="text-[18px]" />
              </button>
              <button type="button" className="btn-icon" title="Отмена" aria-label="Отмена" onClick={cancel}>
                <Icon name="close" className="text-[18px]" />
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                className="btn-icon"
                title={offline ? "Нужна сеть" : "Изменить количество"}
                disabled={offline}
                onClick={() => {
                  setValue(String(current));
                  setEditing(true);
                }}
              >
                <Icon name="edit" className="text-[18px]" />
              </button>
              <button
                type="button"
                className="btn-icon btn-icon-danger"
                disabled={!canRemove || offline}
                title={canRemove ? "Удалить позицию" : "Нельзя удалить последнюю позицию"}
                onClick={onRemove}
              >
                <Icon name="delete" className="text-[18px]" />
              </button>
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}

/**
 * Подтверждение удаления позиции.
 *
 * Не общий `useConfirm`, а своя шторка: у неё есть поле причины, и причина
 * уходит в историю заказа. Кладовщик через неделю прочитает «нет на складе,
 * заменили другим товаром» — а не увидит, что позиция просто исчезла.
 *
 * Поверхность при этом та же самая — `components/cabinet/BottomSheet`, на
 * которой стоит и `useConfirm`: вопрос с полем и вопрос без поля обязаны
 * выглядеть одинаково, иначе поле читается как другой род действия.
 *
 * `item` приходит и `null`, и это не проверка на всякий случай: шторка не
 * размонтируется в закрытом виде, а позицию родитель держит до конца ухода.
 */
function RemoveItemSheet({
  open,
  orderId,
  item,
  onChanged,
  onClose,
}: {
  open: boolean;
  orderId: number;
  item: OrderItem | null;
  onChanged: () => Promise<void>;
  onClose: () => void;
}) {
  const showToast = useToast();
  const [comment, setComment] = useState("");
  const [saving, setSaving] = useState(false);
  const ref = useRef<HTMLTextAreaElement>(null);

  // Открылась — поле пустое и своё: прошлая причина относилась к прошлой
  // позиции, и подставлять её к новой значило бы записать в историю чужие слова.
  useEffect(() => {
    if (!open) return;
    setComment("");
    setSaving(false);
    ref.current?.focus();
  }, [open]);

  async function confirm() {
    if (!item) return;
    setSaving(true);
    try {
      const text = comment.trim();
      await deleteOrderItem(orderId, item.id, text ? { comment: text } : null);
      await onChanged();
      showToast("Позиция удалена", "success");
      onClose();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Не удалось удалить", "error");
      setSaving(false);
    }
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Удалить позицию?"
      footer={
        <div className="flex gap-2.5">
          <button
            type="button"
            onClick={onClose}
            className="h-12 flex-1 rounded-lg border border-[#d1d5db] bg-white text-[15px] font-bold text-gray-700 transition-colors hover:bg-gray-50"
          >
            Отмена
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={() => void confirm()}
            className="h-12 flex-1 rounded-lg bg-red-600 text-[15px] font-bold text-white transition-colors hover:bg-red-700 disabled:opacity-60"
          >
            Удалить
          </button>
        </div>
      }
    >
      <div className="flex items-start gap-3">
        <Icon name="delete" className="shrink-0 text-2xl leading-none text-red-500" />
        <div className="min-w-0 flex-1 text-sm leading-relaxed text-gray-700">
          <b className="text-[#111418]">{item?.product_snapshot?.name || "—"}</b>
          <br />
          {/* Не «вернётся на склад»: остаток товара заказами не расходуется
              и не пополняется — он ознакомительный, компания ведёт его сама.
              Обещать возврат значило бы обещать движение, которого нет. */}
          Позиция с количеством <b>{item ? fmtQty(item.quantity) : "—"}</b> исчезнет
          из заказа. Изменение зафиксируется в истории заказа.
        </div>
      </div>
      <textarea
        ref={ref}
        className="rollback-comment mt-3.5"
        value={comment}
        onChange={(e) => setComment(e.target.value)}
        placeholder="Комментарий — необязательно (например: «нет на складе, заменили другим товаром»)"
      />
    </BottomSheet>
  );
}
