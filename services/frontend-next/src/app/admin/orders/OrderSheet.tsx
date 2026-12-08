"use client";

import Link from "next/link";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon, type IconName } from "@/components/icons";
import { num, plural } from "@/lib/format";
import {
  STATUS,
  fmtDateTime,
  fmtMoney,
  fmtQty,
  orderNumber,
  phonePretty,
  statusCls,
  statusLabel,
  tsToDate,
  type OrderDetail,
} from "@/lib/orders";
import { orderPromoLine, struckUnitPrice } from "@/lib/order-promo";

import { HistoryCard } from "@/app/orders/HistoryCard";

/**
 * Карточка заказа в админке — только чтение.
 *
 * Менять статус, состав и сроки может компания, и только она: автор перехода
 * пишется в историю заказа, и админская правка легла бы туда без автора. Ручек
 * для этого в `/admin/orders` нет вовсе, так что кнопок здесь нет не потому,
 * что их не нарисовали.
 *
 * История берётся у кабинета как есть (`app/orders/HistoryCard`): три источника
 * событий сливаются там в одну ленту по правилам, которые в двух экземплярах
 * разошлись бы молча, и один и тот же заказ рассказывал бы про себя разное на
 * двух экранах. Состав — свой, и это не дубль: кабинетный `ItemsCard` целиком
 * про правку (счётчики, пикер товаров, удаление с комментарием), а здесь
 * читают.
 *
 * Шторка, а не отдельная страница: админ идёт по ленте и открывает заказы
 * подряд, и переход на свой адрес терял бы отбор и место в списке на каждом
 * шаге. Адрес при этом всё равно помнит открытый заказ (`?order=`), так что
 * ссылкой карточку можно переслать.
 */

type Props = {
  open: boolean;
  orderId: number | null;
  order: OrderDetail | null;
  loading: boolean;
  error: string;
  onClose: () => void;
  onRetry: () => void;
};

export function OrderSheet({ open, orderId, order, loading, error, onClose, onRetry }: Props) {
  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      wide
      title={
        order?.company_order_number
          ? `Заказ ${orderNumber(order)} · #${order.id}`
          : orderId
            ? `Заказ #${orderId}`
            : "Заказ"
      }
      subtitle={order?.company ? order.company.name : "Карточка заказа"}
    >
      {loading ? (
        <div className="h-64 animate-pulse rounded-xl bg-[#f3f4f6]" />
      ) : error ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-neutral-border px-6 py-10 text-center">
          <Icon name="cloud_off" className="text-[30px] text-neutral-text-secondary" />
          <p className="text-sm font-medium text-neutral-text">{error}</p>
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text hover:bg-gray-50"
          >
            <Icon name="refresh" className="text-lg" />
            Повторить
          </button>
        </div>
      ) : order ? (
        <Body order={order} />
      ) : null}
    </BottomSheet>
  );
}

function Body({ order }: { order: OrderDetail }) {
  const created = tsToDate(order.created_at);
  const updated = tsToDate(order.updated_at);
  const callback = tsToDate(order.callback_scheduled_at);
  const overdue = callback !== null && callback.getTime() < Date.now();
  // Значки вынесены из разметки: `name={...}` со строковыми литералами внутри
  // разбирает генератор карты значков (`npm run icons:check`), и «delivery» он
  // принял бы за имя значка, которого нет.
  const delivery = order.type === "delivery";
  const deliveryIcon: IconName = delivery ? "local_shipping" : "storefront";
  const badgeIcon: IconName = STATUS[order.status]?.icon ?? "sync";
  const promo = orderPromoLine(order);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className={`status-badge ${statusCls(order.status)}`}>
          <Icon name={badgeIcon} />
          {statusLabel(order.status)}
        </span>
        <span className="text-[13px] text-neutral-text-secondary">
          Создан {fmtDateTime(created)}
        </span>
        {updated && created && updated.getTime() !== created.getTime() ? (
          <span className="text-[13px] text-neutral-text-secondary">
            · обновлён {fmtDateTime(updated)}
          </span>
        ) : null}
        {callback ? (
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[12px] font-bold ${
              overdue ? "bg-[#fee2e2] text-[#991b1b]" : "bg-[#ede9fe] text-[#5b21b6]"
            }`}
          >
            <Icon name="phone_callback" className="text-sm" />
            Перезвон {fmtDateTime(callback)}
            {overdue ? " · просрочен" : ""}
          </span>
        ) : null}
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <InfoBlock icon="person" title="Клиент">
          <Line label="Имя" value={order.customer_name || "не указано"} />
          <Line label="Телефон" value={phonePretty(order.phone) || "не указан"} />
          <Line label="Аккаунт" value={`№${order.customer_id}`} />
          {order.customer_comment ? (
            <Line label="Комментарий" value={`«${order.customer_comment}»`} />
          ) : null}
        </InfoBlock>

        <InfoBlock icon={deliveryIcon} title={delivery ? "Доставка" : "Самовывоз"}>
          {delivery ? (
            <Line label="Адрес" value={order.delivery_address || "не указан"} />
          ) : null}
          <Line
            label="Срок"
            value={
              order.delivery_date
                ? new Date(order.delivery_date).toLocaleDateString("ru-RU", {
                    day: "numeric",
                    month: "long",
                  })
                : "не задан"
            }
          />
          {order.manager_comment ? (
            <Line label="Заметка менеджера" value={`«${order.manager_comment}»`} />
          ) : null}
        </InfoBlock>
      </div>

      {order.company ? (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-neutral-border bg-[#f9fafb] p-3">
          <Icon name="storefront" className="text-lg text-neutral-text-secondary" />
          <span className="font-bold text-neutral-text">{order.company.name}</span>
          {/* Куда идут дальше, разбирая заказ: профиль компании, её товары и
              журнал её действий. Три ссылки вместо трёх поисков по админке. */}
          <span className="ml-auto flex flex-wrap gap-2">
            <SheetLink href={`/admin/companies/${order.company.id}`} icon="badge">
              Профиль
            </SheetLink>
            <SheetLink href={`/admin/companies/${order.company.id}/products`} icon="inventory_2">
              Товары
            </SheetLink>
            <SheetLink href={`/admin/activity?company_id=${order.company.id}`} icon="history">
              Журнал
            </SheetLink>
          </span>
        </div>
      ) : null}

      <section className="overflow-hidden rounded-xl border border-neutral-border">
        <header className="flex items-baseline justify-between gap-3 border-b border-neutral-border bg-[#f9fafb] px-4 py-2.5">
          <h3 className="text-sm font-bold text-neutral-text">
            Состав: {plural(order.items.length, "позиция", "позиции", "позиций")}
          </h3>
          <span className="text-sm font-bold text-neutral-text">
            {fmtMoney(order.total_amount)}
          </span>
        </header>
        {order.items.length ? (
          <ul className="divide-y divide-neutral-border/60">
            {order.items.map((item) => {
              const struck = struckUnitPrice(item);
              return (
                <li key={item.id} className="flex items-baseline gap-3 px-4 py-2.5">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-bold text-neutral-text">
                      {item.product_snapshot?.name || "Товар без названия"}
                    </span>
                    <span className="block text-xs text-neutral-text-secondary">
                      {item.product_snapshot?.sku ? `арт. ${item.product_snapshot.sku} · ` : ""}
                      {fmtQty(item.quantity)} {item.product_snapshot?.unit || "шт"} ×{" "}
                      {struck !== null ? <s className="mr-1 text-[#9aa5b1]">{fmtMoney(struck)}</s> : null}
                      {fmtMoney(item.unit_price)}
                    </span>
                  </span>
                  <span className="shrink-0 text-sm font-bold text-neutral-text">
                    {fmtMoney(item.line_total)}
                  </span>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="px-4 py-3 text-sm italic text-neutral-text-secondary">
            Позиций в заказе нет.
          </p>
        )}
        {/* Позиции уже со скидкой: строка говорит, сколько промокод снял, а
            сумма в шапке остаётся суммой к оплате. */}
        {promo ? (
          <div className="flex items-baseline justify-between gap-3 border-t border-neutral-border bg-[#f9fafb] px-4 py-2.5 text-sm text-[#15803d]">
            <span>{promo.label}</span>
            <span className="shrink-0 font-bold">−{fmtMoney(promo.amount)}</span>
          </div>
        ) : null}
      </section>

      {/* Лента истории — та же, что в кабинете. Сервер отдаёт по пять последних
          записей каждого вида, поэтому это хвост, а не весь журнал. */}
      <HistoryCard order={order} />

      {order.other_orders_count ? (
        <p className="text-[13px] text-neutral-text-secondary">
          У этого клиента в этой компании ещё{" "}
          {plural(order.other_orders_count, "заказ", "заказа", "заказов")}. Последние:{" "}
          {order.other_orders
            .slice(0, 5)
            .map((other) => `${orderNumber(other)} (${statusLabel(other.status)})`)
            .join(", ")}
          .
        </p>
      ) : null}

      <p className="text-[13px] text-neutral-text-secondary">
        Раздел только показывает. Статус, состав и сроки меняет компания в своём
        кабинете: у каждого такого действия есть автор, и он записывается в
        историю заказа.
        {order.calls_count
          ? ` Звонков по заказу: ${num(order.calls_count)}.`
          : ""}
      </p>
    </div>
  );
}

function InfoBlock({
  icon,
  title,
  children,
}: {
  icon: IconName;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-neutral-border p-3.5">
      <h3 className="flex items-center gap-1.5 text-sm font-bold text-neutral-text">
        <Icon name={icon} className="text-lg text-neutral-text-secondary" />
        {title}
      </h3>
      <dl className="mt-2 flex flex-col gap-1">{children}</dl>
    </div>
  );
}

function Line({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2 text-[13px]">
      <dt className="shrink-0 text-neutral-text-secondary">{label}:</dt>
      <dd className="min-w-0 break-words font-medium text-neutral-text">{value}</dd>
    </div>
  );
}

function SheetLink({
  href,
  icon,
  children,
}: {
  href: string;
  icon: IconName;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={href}
      className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-neutral-border bg-white px-2.5 text-[13px] font-bold text-neutral-text transition-colors hover:bg-gray-50 md:h-8"
    >
      <Icon name={icon} className="text-base text-neutral-text-secondary" />
      {children}
    </Link>
  );
}
