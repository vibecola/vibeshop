"use client";

import { useNarrow } from "@/app/orders/useNarrow";
import { Icon, type IconName } from "@/components/icons";
import type { AdminOrderRow, AdminOrdersSort } from "@/lib/admin-orders";
import { num, plural } from "@/lib/format";
import {
  STATUS,
  fmtDateTime,
  fmtMoney,
  fmtRelative,
  orderNumber,
  phonePretty,
  statusCls,
  statusLabel,
  tsToDate,
} from "@/lib/orders";

/**
 * Лента заказов площадки.
 *
 * Две раскладки, а не одна с медиазапросом-прятками: на широком экране это
 * таблица (строки сравнивают по столбцам — сумма к сумме, компания к компании),
 * на узком — карточки. Спрятать столбцы CSS умеет, а перенести их в другой
 * порядок и другую иерархию — нет; таблица, ужатая до 390pt, превращается в
 * шесть колонок по сорок пикселей.
 *
 * Компания стоит в каждой строке и стоит рано: это первое, что отличает эту
 * ленту от кабинетной, и вопрос «чей это заказ» здесь задают чаще прочих.
 *
 * Телефон показывается всегда, включая новые заказы. В кабинете он до принятия
 * закрыт (`canShowPhone`), и это правило про компанию: номер открывается, когда
 * заказ взяли в работу. Админ разбирает жалобы и ищет людей по номеру, и
 * закрытый номер означал бы, что найти заказ по нему нельзя ровно в том
 * состоянии, в котором его ищут чаще всего.
 */

type Props = {
  rows: AdminOrderRow[];
  openOrderId: number | null;
  onOpen: (id: number) => void;
  /** Нажатие по названию компании ставит фильтр: это самый частый следующий шаг. */
  onPickCompany: (companyId: number) => void;
  /** Текущий порядок: по нему подсвечен заголовок колонки. */
  sort?: AdminOrdersSort;
  /** Нажатие по заголовку колонки: «Заказ» — по дате создания, «Состав» — по сумме, «Обновлён» — по обновлению. */
  onSort?: (sort: AdminOrdersSort) => void;
};

/**
 * Какой порядок ставит заголовок колонки. «Заказ» переключает между новыми и
 * старыми: у даты создания два направления, и второе нажатие даёт второе.
 */
function nextSort(column: "created" | "amount" | "updated", current: AdminOrdersSort | undefined): AdminOrdersSort {
  if (column === "created") return current === "created" ? "oldest" : "created";
  return column;
}

function sortState(column: "created" | "amount" | "updated", current: AdminOrdersSort | undefined): "ascending" | "descending" | "none" {
  if (column === "created") {
    if (current === "created") return "descending";
    if (current === "oldest") return "ascending";
    return "none";
  }
  return current === column ? "descending" : "none";
}

export function OrdersList({ rows, openOrderId, onOpen, onPickCompany, sort, onSort }: Props) {
  // Одно дерево, а не таблица и карточки разом: две копии строк были бы двумя
  // правдами о том, что можно нажать. Граница та же, что у самого экрана
  // заказов, и по той же причине.
  const narrow = useNarrow();

  if (!narrow) {
    return (
      <div className="overflow-hidden rounded-xl border border-neutral-border bg-white">
        <table className="w-full table-fixed border-collapse text-sm">
          <thead>
            <tr className="border-b border-neutral-border bg-[#f9fafb] text-left">
              <Th className="w-[13%]" sort={sortState("created", sort)} onSort={onSort ? () => onSort(nextSort("created", sort)) : undefined}>
                Заказ
              </Th>
              <Th className="w-[20%]">Клиент</Th>
              <Th className="w-[19%]">Компания</Th>
              <Th className="w-[15%]" sort={sortState("amount", sort)} onSort={onSort ? () => onSort(nextSort("amount", sort)) : undefined}>
                Состав
              </Th>
              <Th className="w-[17%]">Статус</Th>
              {/* 16% и узкое правое поле: при 12% на окне 1024px «Обновлён»
                  со стрелкой сортировки не помещался в ячейку и обрезался. */}
              <Th className="w-[16%] pr-2" sort={sortState("updated", sort)} onSort={onSort ? () => onSort(nextSort("updated", sort)) : undefined}>
                Обновлён
              </Th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.id}
                data-testid="admin-order-row"
                // Строка открывается и с клавиатуры: Tab до неё, Enter или
                // пробел. Без `tabIndex` до заказа нельзя было дойти иначе как
                // мышью.
                tabIndex={0}
                role="button"
                aria-label={`Открыть заказ ${orderNumber(row)}`}
                onClick={() => onOpen(row.id)}
                onKeyDown={(event) => {
                  if (event.key !== "Enter" && event.key !== " ") return;
                  if ((event.target as Element).closest("button, a")) return;
                  event.preventDefault();
                  onOpen(row.id);
                }}
                className={`cursor-pointer border-b border-neutral-border/60 align-top transition-colors last:border-0 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary ${
                  openOrderId === row.id ? "bg-primary/[0.05]" : "hover:bg-[#f9fafb]"
                }`}
              >
                <Td>
                  {/* Крупно — номер, которым заказ называет компания и с которым
                      приходит жалоба; мелко — сквозной id, на нём ссылки. */}
                  <span className="block font-bold text-neutral-text">{orderNumber(row)}</span>
                  {row.company_order_number ? (
                    <span className="block text-xs text-neutral-text-secondary">#{row.id}</span>
                  ) : null}
                  <span className="block text-xs text-neutral-text-secondary">
                    {fmtDateTime(tsToDate(row.created_at))}
                  </span>
                  {row.is_load_test ? <TestMark /> : null}
                </Td>

                <Td>
                  <span className="block truncate font-bold text-neutral-text">
                    {row.customer_name || "Без имени"}
                  </span>
                  <span className="block text-xs text-neutral-text-secondary">
                    {phonePretty(row.phone) || "телефон не указан"}
                  </span>
                  <span className="mt-0.5 flex items-center gap-1 text-xs text-neutral-text-secondary">
                    <Icon name={typeIcon(row)} className="text-sm" />
                    <span className="truncate">
                      {row.type === "delivery"
                        ? row.delivery_address || "адрес не указан"
                        : "самовывоз"}
                    </span>
                  </span>
                </Td>

                <Td>
                  {row.company ? (
                    <button
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation();
                        onPickCompany(row.company!.id);
                      }}
                      title="Оставить в списке только её заказы"
                      className="max-w-full truncate text-left font-bold text-primary hover:underline"
                    >
                      {row.company.name}
                    </button>
                  ) : (
                    // Заказ ссылается на компанию с ON DELETE RESTRICT, так что
                    // в норме такого не бывает. Если случилось — это сигнал, а
                    // не повод спрятать строку.
                    <span className="text-neutral-text-secondary">
                      Компания №{row.company_id} не найдена
                    </span>
                  )}
                </Td>

                <Td>
                  <span className="block font-bold text-neutral-text">
                    {fmtMoney(row.total_amount)}
                  </span>
                  <span className="block text-xs text-neutral-text-secondary">
                    {plural(row.items_count, "позиция", "позиции", "позиций")}
                  </span>
                </Td>

                <Td>
                  <StatusCell row={row} />
                </Td>

                <Td>
                  <span className="text-xs text-neutral-text-secondary">
                    {fmtRelative(tsToDate(row.updated_at))}
                  </span>
                </Td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  return (
      <div className="flex flex-col gap-2.5">
        {rows.map((row) => (
          <button
            key={row.id}
            type="button"
            data-testid="admin-order-card"
            onClick={() => onOpen(row.id)}
            className={`rounded-xl border bg-white p-3.5 text-left transition-colors ${
              openOrderId === row.id
                ? "border-primary bg-primary/[0.04]"
                : "border-neutral-border hover:bg-[#f9fafb]"
            }`}
          >
            <div className="flex items-baseline justify-between gap-3">
              <span className="truncate font-bold text-neutral-text">
                {row.customer_name || "Без имени"}
              </span>
              <span className="shrink-0 font-bold text-neutral-text">
                {fmtMoney(row.total_amount)}
              </span>
            </div>

            <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
              <StatusCell row={row} />
              <span className="text-xs text-neutral-text-secondary">
                №{row.id} · {fmtRelative(tsToDate(row.created_at))}
              </span>
              {row.is_load_test ? <TestMark /> : null}
            </div>

            <div className="mt-1.5 flex items-center gap-1.5 text-[13px] text-neutral-text-secondary">
              <Icon name="storefront" className="shrink-0 text-base" />
              <span className="truncate font-bold text-neutral-text">
                {row.company ? row.company.name : `Компания №${row.company_id} не найдена`}
              </span>
            </div>

            <div className="mt-1 flex items-center gap-1.5 text-[13px] text-neutral-text-secondary">
              <Icon name={typeIcon(row)} className="shrink-0 text-base" />
              <span className="truncate">
                {row.type === "delivery"
                  ? row.delivery_address || "адрес не указан"
                  : "самовывоз"}
              </span>
            </div>

            <div className="mt-1 text-[13px] text-neutral-text-secondary">
              {phonePretty(row.phone) || "телефон не указан"} ·{" "}
              {plural(row.items_count, "позиция", "позиции", "позиций")}
            </div>
          </button>
        ))}
      </div>
  );
}

/**
 * Значок способа получения. Вынесен из разметки, потому что `name={...}` со
 * строковыми литералами внутри разбирает генератор карты значков
 * (`npm run icons:check`): «delivery» он принял бы за имя значка, которого нет.
 */
function typeIcon(row: Pick<AdminOrderRow, "type">): IconName {
  return row.type === "delivery" ? "local_shipping" : "storefront";
}

/** Значок статуса. Подписи и значки статусов живут в `lib/orders.ts`. */
function statusIcon(status: AdminOrderRow["status"]): IconName {
  return STATUS[status]?.icon ?? "sync";
}

/**
 * Статус и, если он есть, просроченный перезвон.
 *
 * Перезвон покрашен, только когда срок прошёл: назначенный на завтра — это не
 * проблема, и красное на нём обесценило бы красное на настоящем просроченном.
 */
function StatusCell({ row }: { row: AdminOrderRow }) {
  const callback = tsToDate(row.callback_scheduled_at);
  const overdue = callback !== null && callback.getTime() < Date.now();

  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <span className={`status-badge ${statusCls(row.status)}`}>
        <Icon name={statusIcon(row.status)} />
        {statusLabel(row.status)}
      </span>
      {callback ? (
        <span
          className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-bold ${
            overdue ? "bg-[#fee2e2] text-[#991b1b]" : "bg-[#f3f4f6] text-[#617589]"
          }`}
        >
          <Icon name="phone_callback" className="text-[13px]" />
          {overdue ? "просрочен" : fmtRelative(callback)}
        </span>
      ) : null}
    </span>
  );
}

/** Метка нагрузочного заказа. Без неё прогон k6 читался бы как продажи. */
function TestMark() {
  return (
    <span className="mt-0.5 inline-flex items-center gap-1 rounded-full bg-[#f3f4f6] px-2 py-0.5 text-[11px] font-bold text-[#617589]">
      <Icon name="bolt" className="text-[13px]" />
      нагрузочный
    </span>
  );
}

/**
 * Заголовок колонки. С `onSort` — кнопка: нажатие меняет порядок, стрелка
 * показывает текущий, `aria-sort` говорит то же диктору. Порядок при этом
 * остаётся в адресе через тот же отбор, что и выпадающий список «Сначала».
 */
function Th({
  children,
  className = "",
  sort,
  onSort,
}: {
  children: React.ReactNode;
  className?: string;
  sort?: "ascending" | "descending" | "none";
  onSort?: () => void;
}) {
  // Имя значка считается вне атрибута: генератор карты значков читает
  // литералы прямо из `name={...}` и принял бы «ascending» за имя значка.
  const arrow: IconName = sort === "ascending" ? "arrow_upward" : "arrow_downward";
  return (
    <th
      aria-sort={onSort && sort !== "none" ? sort : undefined}
      className={`px-4 py-2.5 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary ${className}`}
    >
      {onSort ? (
        <button
          type="button"
          onClick={onSort}
          className={`-mx-1 inline-flex items-center gap-0.5 rounded px-1 uppercase transition-colors hover:text-neutral-text ${
            sort !== "none" ? "text-primary" : ""
          }`}
        >
          {children}
          <Icon name={arrow} className={`text-[14px] ${sort === "none" ? "opacity-0" : ""}`} />
        </button>
      ) : (
        children
      )}
    </th>
  );
}

function Td({ children }: { children: React.ReactNode }) {
  return <td className="px-4 py-3">{children}</td>;
}

export function OrdersSkeleton() {
  return (
    <div className="flex flex-col gap-2.5">
      {[0, 1, 2, 3, 4].map((row) => (
        <div
          key={row}
          className="h-[68px] animate-pulse rounded-xl border border-neutral-border bg-white"
        />
      ))}
    </div>
  );
}
