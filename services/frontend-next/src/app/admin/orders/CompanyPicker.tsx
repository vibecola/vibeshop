"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { fetchAdminOrdersCompanies, type AdminOrdersCompanyRow } from "@/lib/admin-orders";
import { num, plural } from "@/lib/format";
import { fmtRelative, tsToDate } from "@/lib/orders";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Выбор компании для фильтра ленты.
 *
 * Список берётся у `/admin/orders/companies`, а не у поиска компаний в
 * Typesense, хотя такой поиск в админке есть. Причина одна и она существенная:
 * там все компании площадки, а здесь нужны только те, у кого заказы есть. В
 * общем поиске девять из десяти выбранных компаний дали бы пустую ленту, и
 * отличить «у них нет заказов» от «фильтр сломался» было бы нечем. Заодно
 * рядом с названием стоят числа, по которым и выбирают.
 *
 * Поверхность — общая шторка кабинета, со строкой поиска в `toolbar`: список
 * длиннее экрана, и поле, уехавшее наверх вместе с прокруткой, пропадало бы
 * ровно тогда, когда им пользуются.
 */


type Props = {
  selectedId: number | null;
  /** Имя выбранной компании, если оно уже известно ленте: иначе покажем номер. */
  selectedName: string | null;
  includeTest: boolean;
  /**
   * Во всю ширину строки: в шторке фильтров на телефоне кнопка стоит одна, и
   * название компании получает всю строку вместо 14rem.
   */
  full?: boolean;
  onPick: (company: AdminOrdersCompanyRow | null) => void;
};

export function CompanyPicker({ selectedId, selectedName, includeTest, full = false, onPick }: Props) {
  const [open, setOpen] = useState(false);

  const buttons = (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={`inline-flex h-10 max-w-full items-center gap-2 rounded-lg border px-3 text-sm font-bold outline-none transition-colors focus-visible:border-primary focus-visible:ring-2 focus-visible:ring-primary/25 ${
          full ? "min-w-0 flex-1" : ""
        } ${
          selectedId
            ? "border-primary bg-primary/[0.06] text-neutral-text"
            : "border-neutral-border bg-white text-neutral-text hover:bg-gray-50"
        }`}
      >
        <Icon name="storefront" className="text-lg text-neutral-text-secondary" />
        <span className={full ? "min-w-0 flex-1 truncate text-left" : "max-w-[14rem] truncate"}>
          {selectedId ? (selectedName ?? `Компания №${selectedId}`) : "Любая компания"}
        </span>
        <Icon name="keyboard_arrow_down" className="text-lg text-neutral-text-secondary" />
      </button>

      {selectedId ? (
        <button
          type="button"
          onClick={() => onPick(null)}
          title="Снять фильтр по компании"
          className="inline-flex size-10 shrink-0 items-center justify-center rounded-lg border border-neutral-border bg-white text-neutral-text-secondary outline-none transition-colors hover:bg-gray-50 focus-visible:border-primary focus-visible:ring-2 focus-visible:ring-primary/25"
        >
          <Icon name="close" className="text-lg" />
        </button>
      ) : null}
    </>
  );

  return (
    <>
      {full ? <div className="flex items-center gap-2">{buttons}</div> : buttons}

      <CompanySheet
        open={open}
        includeTest={includeTest}
        selectedId={selectedId}
        onClose={() => setOpen(false)}
        onPick={(company) => {
          onPick(company);
          setOpen(false);
        }}
      />
    </>
  );
}

function CompanySheet({
  open,
  includeTest,
  selectedId,
  onClose,
  onPick,
}: {
  open: boolean;
  includeTest: boolean;
  selectedId: number | null;
  onClose: () => void;
  onPick: (company: AdminOrdersCompanyRow | null) => void;
}) {
  const [text, setText] = useState("");
  const [rows, setRows] = useState<AdminOrdersCompanyRow[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  // Гонка ответов: буквы набирают быстрее сети, и ответ на ранний запрос,
  // придя вторым, перезаписал бы выдачу по последнему.
  const requestId = useRef(0);

  useEffect(() => {
    if (!open) return;
    const id = (requestId.current += 1);
    setState("loading");
    const timer = setTimeout(() => {
      fetchAdminOrdersCompanies({ q: text, include_test: includeTest })
        .then((items) => {
          if (id !== requestId.current) return;
          setRows(items);
          setState("ready");
        })
        .catch(() => {
          if (id === requestId.current) setState("error");
        });
    }, text.trim() ? SEARCH_DEBOUNCE_MS : 0);
    return () => clearTimeout(timer);
  }, [open, text, includeTest]);

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Компания"
      subtitle="Только те, у кого есть заказы"
      toolbar={
        <input
          type="search"
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder="Название компании"
          className="h-11 w-full rounded-lg border border-neutral-border bg-white px-3 text-sm text-neutral-text outline-none focus:border-primary"
        />
      }
    >
      <div className="flex flex-col gap-1.5">
        <button
          type="button"
          onClick={() => onPick(null)}
          className={`flex items-center justify-between gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors ${
            selectedId === null
              ? "border-primary bg-primary/[0.04]"
              : "border-neutral-border hover:bg-gray-50"
          }`}
        >
          <span className="text-sm font-bold text-neutral-text">Любая компания</span>
          {selectedId === null ? <Icon name="check" className="text-lg text-primary" /> : null}
        </button>

        {state === "loading" ? (
          <p className="px-1 py-3 text-sm text-neutral-text-secondary">Загружаем…</p>
        ) : null}

        {state === "error" ? (
          <p className="px-1 py-3 text-sm text-neutral-text">
            Список компаний не загрузился. Фильтр по компании сейчас поставить нечем.
          </p>
        ) : null}

        {state === "ready" && rows.length === 0 ? (
          <p className="px-1 py-3 text-sm text-neutral-text-secondary">
            {text.trim()
              ? "Компании с таким названием и заказами нет."
              : "Заказов нет ни у одной компании."}
          </p>
        ) : null}

        {rows.map((company) => {
          const last = tsToDate(company.last_order_at);
          return (
            <button
              key={company.id}
              type="button"
              onClick={() => onPick(company)}
              className={`flex items-center justify-between gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors ${
                selectedId === company.id
                  ? "border-primary bg-primary/[0.04]"
                  : "border-neutral-border hover:bg-gray-50"
              }`}
            >
              <span className="min-w-0">
                <span className="block truncate text-sm font-bold text-neutral-text">
                  {company.name}
                </span>
                <span className="block text-xs text-neutral-text-secondary">
                  {plural(company.orders, "заказ", "заказа", "заказов")}
                  {company.active ? `, ${num(company.active)} в работе` : ""}
                  {last ? ` · последний ${fmtRelative(last)}` : ""}
                </span>
              </span>
              {selectedId === company.id ? (
                <Icon name="check" className="shrink-0 text-lg text-primary" />
              ) : null}
            </button>
          );
        })}
      </div>
    </BottomSheet>
  );
}
