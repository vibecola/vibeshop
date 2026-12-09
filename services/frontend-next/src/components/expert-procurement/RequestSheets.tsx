"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { useToast } from "@/components/ui/Toast";
import { money, plural } from "@/lib/format";
import {
  splitRequest,
  type Offer,
  type ParsedRequest,
  type ProjectRequest,
  type ProjectResponse,
} from "@/lib/procurement";
import {
  deadlineLabel,
  discountText,
  draftsFromParse,
  itemPriceText,
  offerTermsText,
  requestInputs,
  requestsRefusal,
  rewardText,
  uncategorized,
  type DraftRequest,
} from "@/lib/procurement-logic";

import { CategorySheet } from "./CategoryPicker";
import { DraftRequests, useDraftSplit, useRequestReview } from "./RequestBits";
import { BTN_LINE, BTN_LINK, BTN_PRIMARY, ProcPill, requestBadgeTone } from "./ui";

/**
 * Шторки заявки проекта: «Разделить заявку» (разбор нашёл в тексте несколько товаров) и
 * «Сравнение предложений» по одной заявке.
 */

/** Решение по предложению: выбрать, снять выбор, отклонить, вернуть. */
export type OfferActionName = "accept" | "unaccept" | "reject" | "unreject";

/** Запрос, меняющий проект: родитель применяет ответ и показывает отказ сервера. */
export type RunAction = (
  action: () => Promise<ProjectResponse>,
) => Promise<boolean>;

export type SplitPreview = { request: ProjectRequest; sourceText: string; requests: ParsedRequest[] };

export function SplitRequestSheet({ preview, open, busy, run, onClose }: {
  preview: SplitPreview | null;
  open: boolean;
  busy: boolean;
  run: RunAction;
  onClose: () => void;
}) {
  const [drafts, setDrafts] = useState<DraftRequest[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [pickKey, setPickKey] = useState<number | null>(null);
  const [pickOpen, setPickOpen] = useState(false);
  const nextKey = useRef(1);
  const applyingRef = useRef(false);
  const toast = useToast();
  const split = useDraftSplit(setDrafts, nextKey);
  const review = useRequestReview(drafts, setDrafts, nextKey);
  useEffect(() => {
    if (!preview) return;
    setDrafts(draftsFromParse(preview.requests, 1));
    nextKey.current = preview.requests.length + 1;
    setError(null);
    setPickOpen(false);
  }, [preview]);
  const disabled = busy || applying || review.checking;
  const refusal = requestsRefusal(drafts) ?? (drafts.length < 2 ? "Оставьте хотя бы две заявки" : null);
  const missing = uncategorized(drafts).length > 0;
  const picking = drafts.find((d) => d.key === pickKey);

  async function apply() {
    if (!preview || disabled || applyingRef.current || refusal || missing || split.splitting.size) return;
    if (!(await review.check())) return;
    applyingRef.current = true;
    setApplying(true);
    setError(null);
    try {
      const ok = await run(async () => {
        try {
          return await splitRequest(preview.request, preview.sourceText, requestInputs(drafts));
        } catch (failure) {
          setError((failure as Error).message || "Не удалось применить разделение");
          throw failure;
        }
      });
      if (ok) {
        toast("Заявка разделена. Прежние предложения сохранены", "success");
        onClose();
      }
    } finally {
      applyingRef.current = false;
      setApplying(false);
    }
  }

  return <>
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Разделить заявку"
      subtitle="Проверьте товары и категории. Прежняя заявка и предложения останутся в истории."
      wide
      dismissible={!disabled && !pickOpen}
      footer={<div className="flex gap-3">
        <button type="button" disabled={disabled || !!refusal || missing || split.splitting.size > 0}
          onClick={() => void apply()} className={BTN_PRIMARY}>
          {review.checking ? "Проверяем…" : applying ? "Применяем…" : "Применить"}
        </button>
        <button type="button" onClick={onClose} disabled={disabled} className={BTN_LINK}>Отмена</button>
      </div>}
    >
      <DraftRequests drafts={drafts} splitting={split.splitting} disabled={disabled}
        onText={(key, text) => setDrafts((prev) => prev.map((d) => d.key === key ? { ...d, text } : d))}
        onCommit={(draft) => void split.commit(draft)}
        onReview={(draft) => void split.commit(draft, true)}
        onCategory={(key) => { setPickKey(key); setPickOpen(true); }}
        onRemove={(key) => setDrafts((prev) => prev.filter((d) => d.key !== key))}
      />
      {missing ? <p className="mt-3 text-sm text-amber-800">Выберите категории всех товаров</p> : null}
      {refusal ? <p className="mt-3 text-sm text-amber-800">{refusal}</p> : null}
      {review.notice ? <p role="status" className="mt-3 text-sm text-amber-800">{review.notice}</p> : null}
      {error || review.error || split.error ? <p role="alert" className="mt-3 text-sm text-red-600">{error || review.error || split.error}</p> : null}
    </BottomSheet>
    <CategorySheet open={pickOpen} onClose={() => setPickOpen(false)} selectedId={picking?.categoryId ?? null}
      subtitle={picking?.text} busy={disabled}
      onPick={(category) => {
        setDrafts((prev) => prev.map((d) => d.key === pickKey ? {
          ...d, categoryId: category.id, categoryName: category.name, companiesCount: category.companies_count,
        } : d));
        setPickOpen(false);
      }}
    />
  </>;
}

export function CompareOffersSheet({
  request,
  open,
  editable,
  busy,
  onClose,
  onAct,
  onAsk,
}: {
  request: ProjectRequest | null;
  open: boolean;
  editable: boolean;
  busy: boolean;
  onClose: () => void;
  onAct: (offer: Offer, action: OfferActionName) => void;
  onAsk?: (offer: Offer) => void;
}) {
  const [onlyDiff, setOnlyDiff] = useState(false);
  const offers = request?.offers ?? [];
  const closed = !editable || Boolean(request?.is_closed || request?.is_replaced);
  const year = new Date().getFullYear();

  const prices = offers
    .map((o) => o.items[0]?.final_price_kopecks ?? o.items[0]?.price_kopecks ?? null)
    .filter((p): p is number => p !== null && p > 0);
  const minPrice = prices.length > 1 ? Math.min(...prices) : null;
  const deliveryDates = offers
    .map((o) => o.delivery_date)
    .filter((d): d is string => Boolean(d));
  const earliestDelivery =
    deliveryDates.length > 1 ? [...deliveryDates].sort()[0] : null;

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      wide
      title="Сравнение предложений"
      subtitle={request ? `${request.text} · ${plural(offers.length, "предложение", "предложения", "предложений")}` : undefined}
      toolbar={
        <label className="inline-flex min-h-9 cursor-pointer items-center gap-2 text-xs font-semibold text-[#374151]">
          <input
            type="checkbox"
            checked={onlyDiff}
            onChange={(event) => setOnlyDiff(event.target.checked)}
            className="size-4 rounded border-[#CBD5E1] accent-[#0B63E5]"
          />
          Только различия
        </label>
      }
    >
      {request && offers.length > 0 ? (
        <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
          {offers.map((offer, idx) => {
            const won = offer.status === "accepted";
            const rejected = offer.status === "rejected";
            const first = offer.items[0];
            const priceVal = first?.final_price_kopecks ?? first?.price_kopecks ?? null;
            const isBestPrice = minPrice !== null && priceVal === minPrice;
            const isFastest =
              earliestDelivery !== null && offer.delivery_date === earliestDelivery;
            const discount = first ? discountText(first, money) : null;
            const reward = rewardText(offer.reward_kind, offer.reward_value, money);
            const terms = offerTermsText(offer);
            const badgeTone = requestBadgeTone(idx);

            return (
              <div
                key={offer.id}
                className={`flex flex-col overflow-hidden rounded-[20px] border ${
                  won
                    ? "border-[#22A04B] bg-[#F5FBF7] shadow-[0_0_0_2px_rgba(34,160,75,0.12)]"
                    : isBestPrice
                      ? "border-[#0B63E5] bg-white shadow-[0_12px_32px_rgba(11,99,229,0.08)]"
                      : rejected
                        ? "border-[#E4E7EC] bg-[#F7F9FC] opacity-75"
                        : "border-[#E4E7EC] bg-white"
                }`}
              >
                <div className="flex items-center gap-2.5 border-b border-[#EDF0F3] p-4">
                  <span
                    className={`flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-extrabold ${badgeTone}`}
                  >
                    {offer.company.name.trim().charAt(0).toUpperCase()}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-bold text-[#14171F]">
                      {offer.company.name}
                    </p>
                    <p className="text-xs text-[#4B5563]">
                      {plural(offer.items.length, "товар", "товара", "товаров")}
                    </p>
                  </div>
                  {won ? (
                    <ProcPill tone="green">Выбрано</ProcPill>
                  ) : rejected ? (
                    <ProcPill tone="gray">Отклонено</ProcPill>
                  ) : isBestPrice ? (
                    <ProcPill tone="green">Лучшая цена</ProcPill>
                  ) : isFastest ? (
                    <ProcPill tone="blue">Быстрее всех</ProcPill>
                  ) : offer.is_changed ? (
                    <ProcPill tone="amber">Обновлено</ProcPill>
                  ) : null}
                </div>

                {first?.image_url ? (
                  <div className="relative h-36 w-full overflow-hidden bg-[#EEF1F5]">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={first.image_url}
                      alt=""
                      loading="lazy"
                      className="size-full object-cover"
                    />
                  </div>
                ) : null}

                <div className="flex flex-1 flex-col gap-3 p-4">
                  {first ? (
                    <div className="flex flex-col gap-1">
                      <span className="text-[11px] font-bold uppercase tracking-wider text-[#4B5563]">
                        {first.kind === "custom" ? "Свой товар" : "Из каталога"}
                      </span>
                      <p className="line-clamp-2 text-sm font-bold text-[#14171F]">
                        {first.name}
                      </p>
                      <p className="mt-1 text-xl font-extrabold tabular-nums text-[#14171F]">
                        {itemPriceText(first, money)}
                      </p>
                    </div>
                  ) : null}

                  <dl className="m-0 flex flex-col gap-2 border-t border-[#EDF0F3] pt-3 text-xs">
                    <div className="flex justify-between gap-2">
                      <dt className="text-[#4B5563]">Скидка клиенту</dt>
                      <dd className="m-0 font-bold text-[#14602F]">
                        {discount ?? "—"}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-[#4B5563]">Вознаграждение</dt>
                      <dd className="m-0 font-bold text-[#0B4FB8]">
                        {reward ?? "—"}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-[#4B5563]">Срок поставки</dt>
                      <dd
                        className={`m-0 font-bold ${
                          isFastest ? "text-[#14602F]" : "text-[#14171F]"
                        }`}
                      >
                        {offer.delivery_date
                          ? `до ${deadlineLabel(offer.delivery_date, year)}`
                          : "—"}
                      </dd>
                    </div>
                    {!onlyDiff && terms ? (
                      <div className="mt-1 border-t border-[#EDF0F3] pt-2">
                        <dt className="mb-0.5 text-[#4B5563]">Условия</dt>
                        <dd className="m-0 text-[#14171F]">{terms}</dd>
                      </div>
                    ) : null}
                    {!onlyDiff ? (
                      <div className="flex justify-between gap-2">
                        <dt className="text-[#4B5563]">Менеджер</dt>
                        <dd className="m-0 font-semibold text-[#14171F]">
                          {offer.manager_name}
                        </dd>
                      </div>
                    ) : null}
                  </dl>

                  {!closed ? (
                    <div className="mt-auto flex gap-2 border-t border-[#EDF0F3] pt-3">
                      {onAsk ? (
                        <button
                          type="button"
                          onClick={() => onAsk(offer)}
                          className={BTN_LINE}
                        >
                          Спросить
                        </button>
                      ) : null}
                      {won ? (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => onAct(offer, "unaccept")}
                          className={`${BTN_LINE} flex-1`}
                        >
                          Снять выбор
                        </button>
                      ) : rejected ? (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => onAct(offer, "unreject")}
                          className={`${BTN_LINE} flex-1`}
                        >
                          Вернуть
                        </button>
                      ) : (
                        <>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => onAct(offer, "reject")}
                            className={`${BTN_LINE} flex-1`}
                          >
                            Не подходит
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => onAct(offer, "accept")}
                            className={`${BTN_PRIMARY} flex-1`}
                          >
                            Выбрать
                          </button>
                        </>
                      )}
                    </div>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      ) : null}
    </BottomSheet>
  );
}
