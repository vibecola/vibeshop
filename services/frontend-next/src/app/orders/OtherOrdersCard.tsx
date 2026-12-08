"use client";

import { useState } from "react";

import { useConnection } from "@/components/cabinet/useConnection";
import { Icon } from "@/components/icons";
import { pluralize, type OrderDetail } from "@/lib/orders";

import { CustomerOrdersSheet } from "./CustomerOrdersSheet";
import { OrderTicket } from "./OrderTicket";
import { SectionCard } from "./ui";

/**
 * Другие заказы того же клиента.
 *
 * В карточке — пять последних (столько отдаёт сервер вместе с
 * `other_orders_count`). Остальные достаются по кнопке, из шторки с поиском по
 * составу: «он у нас брал такие же петли месяц назад» — вопрос, на который
 * список из пяти строк не отвечает.
 */
export function OtherOrdersCard({
  order,
  onOpenOrder,
}: {
  order: OrderDetail;
  onOpenOrder: (id: number) => void;
}) {
  const { unreachable: offline } = useConnection();
  const [sheetOpen, setSheetOpen] = useState(false);

  const others = (order.other_orders ?? []).slice(0, 5);
  const total = order.other_orders_count || others.length;
  const hasMore = total > others.length;
  const word = pluralize(total, "заказ", "заказа", "заказов");

  return (
    <>
      <SectionCard
        className="mb-4"
        icon="history"
        title="Заказы клиента"
        sub={`${total} ${word}`}
      >
        <div className="section-table">
          {others.length ? (
            <div className="ticket-list">
              {others.map((other) => (
                <OrderTicket key={other.id} order={other} onOpen={onOpenOrder} />
              ))}
            </div>
          ) : (
            <div className="section-body text-sm italic text-gray-400">
              Нет других заказов от этого клиента.
            </div>
          )}
          {hasMore ? (
            <button
              type="button"
              className="other-show-all"
              disabled={offline}
              title={offline ? "Нужна сеть" : undefined}
              onClick={() => setSheetOpen(true)}
            >
              <Icon name="search" />
              Показать все {total} {word}
            </button>
          ) : null}
        </div>
      </SectionCard>

      {/* Шторка стоит всегда, а не по условию: закрытая она уезжает вниз
          переходом, и жест доводит её до края сам — размонтирование обрубило бы
          движение на полпути. Запрос за заказами сторожит `open`. */}
      <CustomerOrdersSheet
        open={sheetOpen}
        order={order}
        onClose={() => setSheetOpen(false)}
        onOpenOrder={onOpenOrder}
      />
    </>
  );
}
