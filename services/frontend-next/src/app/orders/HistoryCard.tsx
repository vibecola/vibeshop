"use client";

import { Icon, type IconName } from "@/components/icons";
import {
  fmtDateTime,
  fmtQty,
  pluralize,
  roleLabel,
  statusLabel,
  tsToDate,
  type OrderDetail,
} from "@/lib/orders";

import { SectionCard } from "./ui";

/**
 * История заказа: смены статуса, звонки и правки состава в одной ленте.
 *
 * Три источника сливаются в один таймлайн, потому что менеджеру важна
 * последовательность событий, а не то, в какую таблицу их записали.
 *
 * Записи истории, порождённые звонком (`call_id`), пропускаются: звонок уже
 * есть в ленте отдельным событием, и без этого фильтра каждый разговор
 * двоился бы — сначала «Звонок — подтвердил», следом «→ В сборке».
 *
 * Сервер отдаёт последние пять записей каждого вида вместе с `*_count`. Лента
 * поэтому — хвост истории, а не вся она; полного журнала в API нет, и рисовать
 * «показать ещё» здесь было бы нечем.
 */

type Event = {
  at: Date;
  icon: IconName;
  dot: string;
  title: string;
  meta: string;
};

function buildEvents(order: OrderDetail): Event[] {
  const events: Event[] = [];

  for (const h of order.history ?? []) {
    if (h.call_id != null) continue;
    const at = tsToDate(h.created_at);
    if (!at) continue;

    let icon: IconName = "sync";
    let dot = "";
    let title = `→ ${statusLabel(h.to_status)}`;
    if (!h.from_status) {
      icon = "add_shopping_cart";
      dot = "gray";
      title = "Создан клиентом";
    } else if (h.to_status === "cancelled") {
      icon = "cancel";
      dot = "red";
      title = "Отменён";
    } else if (h.to_status === "completed") {
      icon = "task_alt";
      dot = "green";
      title = "Выполнен";
    } else if (h.to_status === "in_delivery") {
      icon = "local_shipping";
      dot = "amber";
      title = "Передан в доставку";
    } else if (h.to_status === "confirmed") {
      icon = "check_circle";
      dot = "green";
      title = "Подтверждён";
    } else if (h.to_status === "preparing") {
      icon = "inventory";
      dot = "amber";
      title = "Принят в работу";
    } else if (h.to_status === "ready_for_pickup") {
      icon = "storefront";
      dot = "green";
      title = "Готов к самовывозу";
    } else if (h.to_status === "awaiting_call" && h.from_status !== "new") {
      icon = "undo";
      dot = "amber";
      title = "Возвращён на звонок";
    }

    const meta =
      (h.changed_by_role ? roleLabel(h.changed_by_role) : "") +
      (h.comment ? ` · «${h.comment}»` : "");
    events.push({ at, icon, dot, title, meta });
  }

  for (const c of order.calls ?? []) {
    const at = tsToDate(c.created_at);
    if (!at) continue;
    const map: Record<string, { icon: IconName; dot: string; title: string }> = {
      no_answer: { icon: "phone_missed", dot: "gray", title: "Звонок — не взял трубку" },
      callback_requested: {
        icon: "phone_callback",
        dot: "amber",
        title: "Звонок — просит перезвонить",
      },
      confirmed: { icon: "phone_in_talk", dot: "green", title: "Звонок — подтвердил" },
      cancelled: { icon: "phone_missed", dot: "red", title: "Звонок — отменил" },
    };
    const info = map[c.result] ?? { icon: "call", dot: "", title: "Звонок" };
    const parts: string[] = [];
    if (c.callback_at) parts.push(`перезвон ${fmtDateTime(new Date(c.callback_at))}`);
    if (c.note) parts.push(`«${c.note}»`);
    events.push({ at, ...info, meta: parts.join(" · ") });
  }

  for (const ic of order.item_changes ?? []) {
    const at = tsToDate(ic.created_at);
    if (!at) continue;
    const name = ic.product_name_snapshot || "—";
    const map: Record<string, { icon: IconName; dot: string; title: string }> = {
      item_added: { icon: "add_circle", dot: "green", title: `Добавлена позиция: ${name}` },
      item_removed: { icon: "do_not_disturb_on", dot: "red", title: `Удалена позиция: ${name}` },
      item_quantity_changed: {
        icon: "edit",
        dot: "amber",
        title: `Изменено количество: ${name}`,
      },
    };
    const info = map[ic.change_type] ?? {
      icon: "edit",
      dot: "",
      title: "Изменение позиции",
    };
    const parts: string[] = [];
    if (ic.change_type === "item_quantity_changed") {
      parts.push(`${fmtQty(ic.old_quantity)} → ${fmtQty(ic.new_quantity)}`);
    } else if (ic.change_type === "item_added") {
      parts.push(`+${fmtQty(ic.new_quantity)}`);
    } else if (ic.change_type === "item_removed") {
      parts.push(`было ${fmtQty(ic.old_quantity)}`);
    }
    if (ic.comment) parts.push(`«${ic.comment}»`);
    events.push({ at, ...info, meta: parts.join(" · ") });
  }

  return events.sort((a, b) => a.at.getTime() - b.at.getTime());
}

export function HistoryCard({ order }: { order: OrderDetail }) {
  const events = buildEvents(order);

  return (
    <SectionCard
      className="mb-4"
      icon="schedule"
      title="История"
      sub={`${events.length} ${pluralize(events.length, "событие", "события", "событий")}`}
    >
      <div className="timeline section-table">
        {events.length ? (
          events.map((e, i) => (
            <div className="tl-row" key={i}>
              <div className="tl-when">
                {e.at.toLocaleDateString("ru-RU", { day: "numeric", month: "short" })}
                <br />
                {e.at.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })}
              </div>
              <div className={`tl-dot ${e.dot}`}>
                <Icon name={e.icon} />
              </div>
              <div className="tl-content">
                <b>{e.title}</b>
                {e.meta ? <div className="tl-meta">{e.meta}</div> : null}
              </div>
            </div>
          ))
        ) : (
          <div className="px-4 pb-3 text-sm italic text-gray-400">Событий пока нет.</div>
        )}
      </div>
    </SectionCard>
  );
}
