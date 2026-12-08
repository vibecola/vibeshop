"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { money, plural } from "@/lib/format";
import {
  loadOfferHistory,
  type Offer,
  type OfferRevision,
} from "@/lib/procurement";
import { changeLine, revisionTitle } from "@/lib/procurement-logic";

const DAY = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  day: "numeric",
  month: "long",
});
const TIME = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  hour: "2-digit",
  minute: "2-digit",
});

function revisionTime(iso: string): string {
  const date = new Date(iso);
  return `${DAY.format(date)}, ${TIME.format(date)}`;
}

/**
 * История предложения. Шторка стоит в разметке и закрытой, поэтому запрос
 * сторожит `open`, а предмет разговора родитель держит до конца ухода.
 */
export function OfferHistorySheet({
  offer,
  open,
  onClose,
  load = loadOfferHistory,
  rewardHeading,
}: {
  offer: Offer | null;
  open: boolean;
  onClose: () => void;
  /** Откуда читать историю: у дизайнера своя ручка, у админки — `/admin/procurement`. */
  load?: (id: number) => Promise<{ revisions: OfferRevision[] }>;
  /** Подпись строки вознаграждения не от лица дизайнера («вам»), а для стороннего читателя. */
  rewardHeading?: string;
}) {
  const [revisions, setRevisions] = useState<OfferRevision[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const offerId = offer?.id ?? null;

  useEffect(() => {
    if (!open || offerId === null) return;
    let stale = false;
    setRevisions(null);
    setError(null);
    load(offerId).then(
      (history) => {
        if (!stale) setRevisions(history.revisions);
      },
      (failure: Error) => {
        if (!stale) setError(failure.message);
      },
    );
    return () => {
      stale = true;
    };
  }, [open, offerId, load]);

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="История изменений"
      subtitle={offer?.company.name}
    >
      {error ? (
        <p className="text-sm text-neutral-text-secondary">{error}</p>
      ) : null}
      {!error && !revisions ? (
        <div className="h-40 animate-pulse rounded-xl bg-gray-100" />
      ) : null}
      {revisions?.map((revision, index) => (
        <div
          key={revision.id}
          className="grid grid-cols-[20px_1fr] gap-2.5 pt-3 first:pt-0"
        >
          <span
            className={`m-[5px] size-2.5 rounded-full ${index === 0 ? "bg-primary" : "bg-gray-300"}`}
          />
          <div className="min-w-0">
            <p className="text-xs text-neutral-text-secondary">
              {revisionTime(revision.created_at)}
            </p>
            <p className="text-sm font-bold text-neutral-text">
              {revisionTitle(revision.kind, index === revisions.length - 1)}
            </p>
            {revision.kind !== "withdrawn" && revision.changes.length === 0 ? (
              <p className="text-[13px] text-neutral-text-secondary">
                {plural(revision.items.length, "товар", "товара", "товаров")}
              </p>
            ) : null}
            {revision.changes.map((change, changeIndex) => {
              const base = changeLine(change, money);
              const line =
                rewardHeading && change.type === "reward_changed"
                  ? { ...base, heading: rewardHeading }
                  : base;
              return (
                <div
                  key={changeIndex}
                  className="mt-1.5 rounded-[10px] bg-[#f7f8fa] p-2.5 text-[13px]"
                >
                  <p className="font-bold text-neutral-text">{line.heading}</p>
                  {line.was && line.now ? (
                    <dl className="m-0 mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
                      <dt className="text-neutral-text-secondary">Было</dt>
                      <dd className="m-0 whitespace-pre-line text-neutral-text-secondary">
                        {line.was}
                      </dd>
                      <dt className="text-neutral-text-secondary">Стало</dt>
                      <dd className="m-0 whitespace-pre-line font-bold text-neutral-text">
                        {line.now}
                      </dd>
                    </dl>
                  ) : (
                    // Добавлен или убран: значение одно, «было/стало» тут лишнее.
                    <p className="mt-0.5 whitespace-pre-line text-neutral-text">
                      {line.now ?? line.was}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      ))}
    </BottomSheet>
  );
}
