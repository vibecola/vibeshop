"use client";

import { Fragment } from "react";

import { Icon } from "@/components/icons";
import {
  fmtMoney,
  fmtQty,
  fmtRelative,
  orderNumber,
  pluralize,
  toNum,
  tsToDate,
  type OtherOrderPreview,
} from "@/lib/orders";

import { StatusBadge } from "./ui";

/**
 * «Билет» другого заказа того же клиента — общий и для карточки в детали, и для
 * шторки поиска. В оригинале это была `renderOrderTicket(other, query)`,
 * собиравшая строку HTML.
 *
 * Подсветку совпадений оригинал делал вручную: резал строку, экранировал куски
 * и склеивал вокруг `<mark>`. Здесь она возвращает узлы, поэтому экранировать
 * нечего — название товара это чужой текст, и один пропущенный `escapeHtml`
 * в той схеме стоил бы дорого.
 */

function Highlight({ text, query }: { text: string; query: string }) {
  if (!query) return <>{text}</>;
  const idx = text.toLowerCase().indexOf(query.toLowerCase());
  if (idx === -1) return <>{text}</>;
  return (
    <>
      {text.slice(0, idx)}
      <mark className="ticket-mark">{text.slice(idx, idx + query.length)}</mark>
      {text.slice(idx + query.length)}
    </>
  );
}

export function OrderTicket({
  order,
  query = "",
  onOpen,
}: {
  order: OtherOrderPreview;
  query?: string;
  onOpen: (id: number) => void;
}) {
  const items = order.top_items ?? [];
  const restCount = (order.items_count || 0) - items.length;
  const matched = order.matched_items ?? [];
  const number = orderNumber(order);
  // Сколько по счёту этот заказ у самого покупателя в этой компании — не номер
  // заказа, а история отношений с клиентом, и подписан он поэтому словами.
  const seq = order.sequence_number;

  return (
    <button
      type="button"
      className="order-ticket"
      aria-label={`Открыть заказ ${number}`}
      onClick={() => onOpen(order.id)}
    >
      <div className="ticket-body">
        <div className="ticket-header">
          <span className="ticket-seq">{number}</span>
          <span className="ticket-date">{fmtRelative(tsToDate(order.created_at))}</span>
          {seq ? <span className="ticket-seq-tag">{seq}-й заказ</span> : null}
          <StatusBadge status={order.status} className="ticket-status" />
          <span className="ticket-total">{fmtMoney(order.total_amount)}</span>
        </div>

        <ul className="ticket-items">
          {items.length ? (
            items.map((item, i) => {
              const qty = toNum(item.quantity);
              const lineTotal = toNum(item.line_total);
              return (
                <li className="ticket-item" key={`${order.id}-${i}`}>
                  <span className="ticket-item-dot" />
                  <span className="ticket-item-name">
                    <Highlight text={item.name || "—"} query={query} />
                  </span>
                  <span className="ticket-item-qty">
                    {qty !== null ? fmtQty(qty) : "?"}
                    <span className="ticket-item-unit"> {item.unit || "шт"}</span>
                  </span>
                  {lineTotal !== null ? (
                    <span className="ticket-item-price">{fmtMoney(lineTotal)}</span>
                  ) : null}
                </li>
              );
            })
          ) : (
            <li className="ticket-item ticket-item-empty">
              <span className="ticket-item-name italic">Состав не сохранён</span>
            </li>
          )}
        </ul>

        {restCount > 0 ? (
          <div className="ticket-more">
            + ещё {restCount} {pluralize(restCount, "позиция", "позиции", "позиций")}
          </div>
        ) : null}

        {matched.length ? (
          <div className="ticket-matched">
            <Icon name="search" className="text-[13px]" />
            <span className="ticket-matched-text">
              {matched.map((m, i) => (
                <Fragment key={i}>
                  {i > 0 ? " · " : null}
                  <Highlight text={m} query={query} />
                </Fragment>
              ))}
            </span>
          </div>
        ) : null}
      </div>
      <Icon name="chevron_right" className="ticket-chev" />
    </button>
  );
}
