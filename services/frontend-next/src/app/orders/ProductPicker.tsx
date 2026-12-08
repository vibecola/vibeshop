"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import {
  addOrderItem,
  deleteOrderItem,
  fmtMoney,
  orderNumber,
  patchOrderItem,
  searchPickerProducts,
  toNum,
  type OrderDetail,
  type OrderItem,
  type PickerProduct,
} from "@/lib/orders";

/**
 * Пикер товаров: добавление позиций в заказ прямо из каталога.
 *
 * Товары ищет Typesense по ключу компании — тот же источник, что у /products.
 * Шторка не закрывается после добавления: обычный сценарий это «добить заказ»
 * на две-три позиции подряд.
 *
 * Поверхность — общая шторка кабинета (`components/cabinet/BottomSheet`), а не
 * своя рамка: на телефоне снизу, выше 768px диалог посреди экрана. Строка
 * поиска стоит в `toolbar`, подсказка про плюс — в подвале: обе не уезжают
 * вместе с выдачей, а выдача здесь длиннее экрана всегда.
 *
 * У каждой строки свой счётчик, и запрос уходит с задержкой в 400 мс после
 * последнего клика. Так «плюс, плюс, плюс» превращается в один POST с
 * количеством 3, а не в три запроса, каждый из которых пересобирал бы состав
 * заказа. Ровно та же задержка была в оригинале, и по той же причине.
 *
 * Сам счётчик на время запроса не запирается: нажатия, сделанные пока ответ в
 * пути, копятся в нём и уходят следующим заходом дебаунса. Как это уживается с
 * приехавшим ответом — у `sent` ниже.
 *
 * Убрать позицию можно, доведя счётчик до нуля: у строки, уже попавшей в заказ,
 * ноль означает DELETE. Отдельной кнопки удаления здесь нет намеренно — она
 * есть в составе заказа, вместе с подтверждением и полем причины.
 */

const SEARCH_DEBOUNCE_MS = 220;
const COMMIT_DEBOUNCE_MS = 400;

type Props = {
  open: boolean;
  order: OrderDetail;
  /** Перечитать заказ после изменения состава. */
  onChanged: () => Promise<void>;
  onClose: () => void;
};

export function ProductPicker({ open, order, onChanged, onClose }: Props) {
  const showToast = useToast();
  const [text, setText] = useState("");
  const [applied, setApplied] = useState("");
  const [products, setProducts] = useState<PickerProduct[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const inputRef = useRef<HTMLInputElement>(null);
  const seq = useRef(0);

  useEffect(() => {
    if (!open) return;
    const timer = setTimeout(() => inputRef.current?.focus(), 50);
    return () => clearTimeout(timer);
  }, [open]);

  // Закрыли — запрос сбрасывается: в следующий раз пикер открывается с
  // каталогом, а не с остатком прошлого поиска.
  useEffect(() => {
    if (!open) setText("");
  }, [open]);

  useEffect(() => {
    const timer = setTimeout(() => setApplied(text.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [text]);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    const my = ++seq.current;
    searchPickerProducts(applied)
      .then((items) => {
        if (!alive || my !== seq.current) return;
        setProducts(items);
        setState("ready");
      })
      .catch(() => {
        if (!alive || my !== seq.current) return;
        setState("error");
      });
    return () => {
      alive = false;
    };
  }, [open, applied]);

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      wide
      title="Добавить позицию"
      subtitle={`Заказ ${orderNumber(order)}`}
      toolbar={
        <div className="relative">
          <Icon name="search" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[20px] text-gray-400" />
          <input
            ref={inputRef}
            type="text"
            autoComplete="off"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Поиск по названию или артикулу…"
            className="w-full rounded-xl border-none bg-[#f0f2f4] py-2.5 pl-10 pr-10 text-sm text-[#111418] placeholder-[#94a3b8] transition-all focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
          />
          {text ? (
            <button
              type="button"
              onClick={() => {
                setText("");
                inputRef.current?.focus();
              }}
              className="absolute right-2 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-md text-gray-400 transition-colors hover:bg-gray-100 hover:text-[#111418]"
            >
              <Icon name="close" className="text-[18px]" />
            </button>
          ) : null}
        </div>
      }
      footer={
        <div className="picker-tip flex items-center gap-1.5 text-[11px] text-[#617589]">
          <Icon name="bolt" className="text-[14px] text-[#94a3b8]" />
          <span>
            Нажмите{" "}
            <span className="picker-add-pill">
              <Icon name="add" className="text-[13px]" />
            </span>{" "}
            чтобы добавить. Чтобы убрать — уменьшите количество до 0.
          </span>
        </div>
      }
    >
      {/* Строки выходят за отступы тела шторки: у них своё поле
          и свои разделители, и читаются они полосами во всю ширину. */}
      <div className="product-picker-list -mx-4 -my-4 md:-mx-6 md:-my-5">
        {state === "loading" ? (
          <div className="flex items-center justify-center gap-2 py-12 text-sm text-[#94a3b8]">
            <Icon name="progress_activity" className="picker-spin text-[18px]" />
            Загрузка каталога…
          </div>
        ) : state === "error" ? (
          <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
            <Icon name="error" className="mb-2 text-[48px] text-red-300" />
            <p className="font-semibold text-[#111418]">Не удалось загрузить каталог</p>
            <p className="mt-1 text-sm text-[#617589]">
              Проверьте соединение и попробуйте снова
            </p>
          </div>
        ) : products.length === 0 ? (
          <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
            <Icon name="search_off" className="mb-2 text-[48px] text-gray-300" />
            <p className="font-semibold text-[#111418]">Ничего не найдено</p>
            <p className="mt-1 text-sm text-[#617589]">Попробуйте другой запрос</p>
          </div>
        ) : (
          products.map((product) => (
            <PickerRow
              key={product.id}
              product={product}
              orderId={order.id}
              lineItem={order.items.find((it) => it.product_id === product.id) ?? null}
              onChanged={onChanged}
              onError={(msg) => showToast(msg, "error")}
              onSuccess={(msg) => showToast(msg, "success")}
            />
          ))
        )}
      </div>
    </BottomSheet>
  );
}

function PickerRow({
  product,
  orderId,
  lineItem,
  onChanged,
  onError,
  onSuccess,
}: {
  product: PickerProduct;
  orderId: number;
  lineItem: OrderItem | null;
  onChanged: () => Promise<void>;
  onError: (message: string) => void;
  onSuccess: (message: string) => void;
}) {
  // Что сейчас в заказе. Это же значение — точка отсчёта дебаунса: пока
  // счётчик равен ему, отправлять нечего.
  const committed = lineItem ? (toNum(lineItem.quantity) ?? 0) : 0;
  const [qty, setQty] = useState(committed);
  const [saving, setSaving] = useState(false);

  /**
   * Количество, которое ушло последним запросом.
   *
   * Счётчик во время запроса не блокируется — палец быстрее сети, и
   * заблокированный плюс на полсекунды означает потерянные нажатия там, где
   * заказ добивают на три позиции подряд. Значит, ответ может приехать, когда
   * человек уже нажал ещё раз, и кто-то один должен выиграть. Выигрывает
   * человек: серверное число принимается только пока счётчик равен
   * отправленному, а если он ушёл вперёд — остаётся как есть, и следующий
   * заход дебаунса досылает разницу.
   */
  const sent = useRef(committed);

  useEffect(() => {
    setQty((v) => (v === sent.current ? committed : v));
  }, [committed]);

  useEffect(() => {
    // Два запроса по одной строке разом не уходят: пока предыдущий в полёте,
    // отправлять нечего — по его возвращении эффект пересчитается сам.
    if (saving || qty === committed) return;
    const timer = setTimeout(async () => {
      sent.current = qty;
      setSaving(true);
      try {
        if (lineItem) {
          if (qty <= 0) {
            // А про удаление сказать надо: позиция исчезает из списка за
            // спиной пикера, и ноль в счётчике на её месте не отличается от
            // «ещё не добавляли».
            await deleteOrderItem(orderId, lineItem.id);
            await onChanged();
            onSuccess("Позиция убрана из заказа");
          } else {
            await patchOrderItem(orderId, lineItem.id, { quantity: String(qty) });
            await onChanged();
          }
        } else if (qty > 0) {
          // Уведомления об удачном добавлении нет намеренно: строка и без него
          // говорит, что попала в заказ — счётчиком, отметкой «в заказе» и
          // составом заказа за спиной пикера. Добить заказ на три позиции
          // значило три всплывающих окна подряд поверх того же самого списка.
          await addOrderItem(orderId, { product_id: product.id, quantity: String(qty) });
          await onChanged();
        }
      } catch (err) {
        onError(err instanceof Error ? err.message : "Не удалось обновить");
        sent.current = committed;
        setQty(committed);
      } finally {
        setSaving(false);
      }
    }, COMMIT_DEBOUNCE_MS);
    return () => clearTimeout(timer);
    // Намеренно без onChanged/onSuccess/onError в зависимостях: они
    // пересоздаются на каждый рендер родителя, и таймер сбрасывался бы,
    // не успев сработать.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qty, committed, saving, lineItem, orderId, product.id, product.name]);

  const inOrder = !!lineItem;

  return (
    <div
      className={`picker-row ${inOrder ? "is-in-order" : ""} ${qty === 0 ? "is-zero" : ""} ${
        saving ? "is-saving" : ""
      }`}
    >
      <div className="product-thumb">
        {product.image_thumbnail ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={product.image_thumbnail} alt="" />
        ) : (
          <Icon name="image" className="text-[22px] text-[#cbd5e1]" />
        )}
      </div>

      <div className="picker-row-body">
        {/* Typesense отдаёт подсветку уже экранированной, с <mark> вокруг
            совпадений — это единственный безопасный способ показать, за что
            товар нашёлся при нечётком и многословном запросе. */}
        {product.hlName ? (
          <div
            className="picker-row-name"
            dangerouslySetInnerHTML={{ __html: product.hlName }}
          />
        ) : (
          <div className="picker-row-name">{product.name || "—"}</div>
        )}
        <div className="picker-row-meta">
          <span className="product-sku">
            SKU ·{" "}
            {product.hlSku ? (
              <span dangerouslySetInnerHTML={{ __html: product.hlSku }} />
            ) : (
              (product.sku ?? "—")
            )}
          </span>
          {product.brand ? <span className="product-brand">{product.brand}</span> : null}
          {inOrder ? (
            <span className="product-in-order">
              <Icon name="check_circle" className="align-[-2px] text-[12px]" />
              в заказе
            </span>
          ) : null}
        </div>
      </div>

      <div className="picker-row-actions">
        <div className="picker-row-price">{fmtMoney(product.price ?? null)}</div>
        <div className="picker-qty">
          <button
            type="button"
            className="picker-qty-step"
            aria-label="Уменьшить"
            disabled={qty <= 0}
            onClick={() => setQty((v) => Math.max(0, v - 1))}
          >
            <Icon name="remove" className="text-[16px]" />
          </button>
          <input
            className="picker-qty-input"
            type="number"
            min={0}
            inputMode="numeric"
            value={qty}
            onChange={(e) => {
              const v = Number.parseInt(e.target.value, 10);
              setQty(Number.isFinite(v) && v >= 0 ? v : 0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                (e.target as HTMLInputElement).blur();
              }
            }}
          />
          <button
            type="button"
            className="picker-qty-step"
            aria-label="Увеличить"
            onClick={() => setQty((v) => v + 1)}
          >
            <Icon name="add" className="text-[16px]" />
          </button>
        </div>
      </div>
    </div>
  );
}
