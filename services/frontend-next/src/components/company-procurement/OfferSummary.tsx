"use client";

import { useState } from "react";

import { CustomCover, CustomItemDetails } from "@/components/expert-procurement/CustomItemDetails";
import { Icon } from "@/components/icons";
import { money } from "@/lib/format";
import type { CompanyOffer, CompanyOfferItem } from "@/lib/procurement-company";
import { legacyTerms } from "@/lib/procurement-company-logic";
import { deadlineLabel } from "@/lib/procurement-logic";

/**
 * Предложение компании только для чтения: товары, условия и
 * контакт. Цены те, что зафиксированы при ответе; снятый с продажи товар остаётся строкой.
 */
export function OfferSummary({
  offer,
  past = false,
  action,
}: {
  offer: CompanyOffer;
  /** Заявка закрыта или удалена: «Что вы предлагали». */
  past?: boolean;
  /** Кнопки справа от заголовка («Дополнить или изменить»). */
  action?: React.ReactNode;
}) {
  const terms = legacyTerms(offer);
  const prices = offer.items.flatMap((item) => {
    const price = item.final_price_kopecks ?? item.price_kopecks;
    return price === null ? [] : [price];
  });
  const total = prices.length > 0 && prices.length === offer.items.length
    ? prices.reduce((sum, price) => sum + price, 0)
    : null;
  const row = (item: CompanyOfferItem, index: number) => (
    <SummaryItem
      key={item.product_id ?? `c${index}:${item.name}`}
      item={item}
    />
  );

  return (
    <section
      aria-labelledby="offer-summary"
      className="overflow-hidden rounded-[18px] border border-proc-border bg-proc-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-[18px] md:px-6">
        <div className="min-w-0">
          <h2 id="offer-summary" className="text-lg font-bold text-proc-ink">
            {past ? "Что вы предлагали" : "Ваше предложение"}
          </h2>
          {action ? (
            <p className="mt-0.5 text-[13px] text-proc-muted">
              Добавьте товары, измените скидки или обновите условия.
            </p>
          ) : null}
        </div>
        {action}
      </div>

      <ul className="m-0 list-none divide-y divide-proc-divider border-t border-proc-divider p-0">{offer.items.map(row)}</ul>

      {total !== null ? (
        <p className="flex items-center justify-between gap-3 border-t border-proc-divider px-4 py-4 text-[15px] text-proc-muted md:px-6">
          Итого по предложению
          <strong className="text-lg tabular-nums text-proc-ink">
            {offer.items.some((item) => item.price_from) ? "от " : ""}{money(total)}
          </strong>
        </p>
      ) : null}

      <dl className="m-0 grid grid-cols-1 gap-x-6 gap-y-1.5 border-t border-proc-divider bg-proc-page px-4 py-4 text-sm md:grid-cols-[max-content_1fr] md:gap-y-2 md:px-6">
        {offer.delivery_date ? (
          <Row label="Дата поставки">{deadlineLabel(offer.delivery_date, 0)}</Row>
        ) : null}
        <Row label="Контакт">
          {[offer.manager_name, offer.manager_phone].filter(Boolean).join(" · ")}
        </Row>
        {terms ? (
          <Row label="Условия">
            <span className="whitespace-pre-line">{terms}</span>
          </Row>
        ) : null}
      </dl>
    </section>
  );
}

function SummaryItem({ item }: { item: CompanyOfferItem }) {
  const [broken, setBroken] = useState(false);
  const custom = item.kind === "custom";
  const price = item.final_price_kopecks ?? item.price_kopecks;

  return (
    <li
      className={`flex gap-4 px-4 py-3.5 md:px-6 ${
        custom ? "items-start" : "items-center"
      }`}
    >
      {custom ? (
        <CustomCover files={item.files} className="size-12 shrink-0 rounded-[10px] bg-proc-neutral" />
      ) : (
        <span className="size-12 shrink-0 overflow-hidden rounded-[10px] bg-proc-neutral">
          {item.image_url && !broken ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={item.image_url}
              alt=""
              loading="lazy"
              ref={(img) => {
                if (img && img.complete && img.naturalWidth === 0) setBroken(true);
              }}
              onError={() => setBroken(true)}
              className={`size-full object-cover ${item.is_live ? "" : "opacity-50"}`}
            />
          ) : (
            <span className="flex size-full items-center justify-center text-proc-muted">
              <Icon name="image" className="text-xl" />
            </span>
          )}
        </span>
      )}
      <div className="min-w-0 flex-1">
        <p className="text-[15px] font-semibold leading-snug text-proc-ink [overflow-wrap:anywhere]">{item.name}</p>
        {!item.is_live ? (
          <p className="mt-0.5 text-[13px] font-bold text-proc-amber-ink">Снят с продажи</p>
        ) : null}
        {custom ? <CustomItemDetails description={item.description} files={item.files} /> : null}
      </div>
      <div className="shrink-0 text-right">
        <p className="text-[15px] font-bold text-proc-ink">
          {price !== null ? `${item.price_from ? "от " : ""}${money(price)}` : "Цена по запросу"}
        </p>
      </div>
    </li>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-proc-muted max-md:mt-1.5 max-md:text-xs">{label}</dt>
      <dd className="m-0 text-proc-ink [overflow-wrap:anywhere]">{children}</dd>
    </>
  );
}
