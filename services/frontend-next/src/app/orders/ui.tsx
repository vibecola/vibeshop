"use client";

import { useEffect, useRef, useState } from "react";

import { Icon, type IconName } from "@/components/icons";
import { canShowPhone, fmtMoney, phonePretty, statusCls, statusLabel, type OrderListItem } from "@/lib/orders";

/**
 * Мелочь, общая для всех карточек раздела «Заказы»: бейдж статуса,
 * сворачиваемая секция и кнопка копирования телефона.
 *
 * В оригинале это были функции-конструкторы строк (`sectionHead`, `bindCollapse`).
 * Свёрнутое состояние там прятало содержимое через CSS `display:none`; здесь оно
 * просто не рендерится — результат тот же, а разметка не копится в DOM.
 *
 * Своей модальной обёртки здесь больше нет: все три окна раздела — заказы
 * клиента, выбор товара, удаление позиции — стоят на общей шторке кабинета
 * (`components/cabinet/BottomSheet`). Рамка, у которой свой Escape, своё
 * затемнение и нет замка прокрутки, была четвёртой копией той же двери.
 */

export function StatusBadge({
  status,
  icon,
  className = "",
}: {
  status: string;
  icon?: IconName;
  className?: string;
}) {
  return (
    <span className={`status-badge ${statusCls(status)} ${className}`}>
      {icon ? <Icon name={icon} /> : null}
      {statusLabel(status)}
    </span>
  );
}

type SectionProps = {
  icon: IconName;
  title: string;
  sub?: string;
  /** Кнопки в правом углу шапки. Клик по ним не сворачивает секцию. */
  actions?: React.ReactNode;
  className?: string;
  children: React.ReactNode;
};

export function SectionCard({
  icon,
  title,
  sub,
  actions,
  className = "",
  children,
}: SectionProps) {
  const [collapsed, setCollapsed] = useState(false);

  return (
    <div className={`section-card ${collapsed ? "collapsed" : ""} ${className}`}>
      <div
        className="section-head"
        role="button"
        tabIndex={0}
        onClick={(e) => {
          // Кнопка внутри шапки — это её собственное действие, а не сворачивание.
          if ((e.target as HTMLElement).closest(".section-actions button")) return;
          setCollapsed((v) => !v);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            setCollapsed((v) => !v);
          }
        }}
      >
        <Icon name={icon} />
        {title}
        {sub ? <span className="section-sub">{sub}</span> : null}
        <span className="section-actions">
          {actions}
          <Icon name="keyboard_arrow_down" className="chev text-[20px]" />
        </span>
      </div>
      {collapsed ? null : children}
    </div>
  );
}

/**
 * Копирование телефона в буфер.
 *
 * Галочка вместо иконки на 1.2 секунды — единственный отклик, который менеджер
 * видит, не отрывая глаз от номера; тост сверху он в этот момент не читает, но
 * тот остаётся: в буфер могло и не попасть, и тогда сказать об этом нечем.
 */
export function PhoneCopyButton({
  phone,
  onDone,
  onFail,
}: {
  phone: string | null;
  onDone: () => void;
  onFail: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  return (
    <button
      type="button"
      title="Скопировать" aria-label="Скопировать"
      className={`phone-copy-btn ${copied ? "copied" : ""}`}
      onClick={async (e) => {
        e.stopPropagation();
        try {
          await navigator.clipboard.writeText(phone || "");
          setCopied(true);
          if (timer.current) clearTimeout(timer.current);
          timer.current = setTimeout(() => setCopied(false), 1200);
          onDone();
        } catch {
          onFail();
        }
      }}
    >
      <Icon name={copied ? "check" : "content_copy"} className="text-[16px]" />
    </button>
  );
}

type InfoOrder = Pick<OrderListItem, "type" | "delivery_address" | "phone" | "status" | "total_amount">;

/**
 * Строка «тип доставки/адрес, телефон, сумма» — общая для шапки открытой
 * карточки и заглушки «заказ не сохранён на телефоне». Различия приезжают
 * пропами, а не флагом «я заглушка»: `where` решает, что пишет первый пункт
 * (шапка знает статус и так, заглушке нужен адрес), `phoneAction` — только у
 * шапки есть кнопка копирования, `showTotal` — сумму заглушка показывает,
 * шапка нет: она и так стоит в карточке действий ниже.
 */
export function OrderInfoBar({
  order,
  where,
  phoneAction,
  showTotal = false,
}: {
  order: InfoOrder;
  where: "type" | "address";
  phoneAction?: React.ReactNode;
  showTotal?: boolean;
}) {
  const isDelivery = order.type === "delivery";
  const showPhone = canShowPhone(order.status) && !!order.phone;
  return (
    <div className="order-info-bar mb-3">
      <div className="order-info-item">
        {isDelivery ? <Icon name="local_shipping" /> : <Icon name="storefront" />}
        <span>
          {where === "type"
            ? isDelivery
              ? "Доставка"
              : "Самовывоз"
            : isDelivery
              ? order.delivery_address || "Адрес не указан"
              : "Самовывоз"}
        </span>
      </div>
      {showPhone ? (
        <>
          <div className="order-info-sep" />
          <div className="order-info-item order-info-phone">
            <Icon name="call" />
            <span>{phonePretty(order.phone)}</span>
            {phoneAction}
          </div>
        </>
      ) : null}
      {showTotal ? (
        <>
          <div className="order-info-sep" />
          <div className="order-info-item">
            <span>{fmtMoney(order.total_amount)}</span>
          </div>
        </>
      ) : null}
    </div>
  );
}
