"use client";

import Link from "next/link";
import { useState } from "react";

import { Lightbox } from "@/components/expert-projects/editor/Lightbox";
import { Icon } from "@/components/icons";
import { money, plural } from "@/lib/format";
import type { Offer, OfferItem } from "@/lib/procurement";
import {
  deadlineLabel,
  discountText,
  itemPriceText,
  offerDates,
  offerTermsText,
  offerTotalText,
  overBudget,
  priceChange,
  rewardText,
} from "@/lib/procurement-logic";

import { CustomCover, CustomItemDetails } from "./CustomItemDetails";
import { BTN_LINE, BTN_PRIMARY, ProcPill, requestBadgeTone } from "./ui";

/**
 * Предложение компании. Цена и скидка из ответа, а не из каталога: компания
 * назвала их в этот момент. Разошлась с каталогом — стоит строка рядом.
 */
export function OfferCard({
  offer,
  fresh,
  closed,
  won,
  lost,
  budget,
  quantityValue,
  busy,
  onReject,
  onUnreject,
  onAccept,
  onHistory,
  onUnaccept,
  onOpenOffer,
  onOpenChat,
  messagesCount = 0,
  hasUnreadMessages = false,
  active = false,
  catalogLinks = true,
  requestLabel,
}: {
  offer: Offer;
  /** «Новое»: см. `collectNew`, поле `is_new` гаснет на первом же перечитывании. */
  fresh: boolean;
  /** Проект закрыт (или карточку смотрит админ): решать больше нечего. */
  closed: boolean;
  /** Предложение выбрано. Выбрать можно несколько, поэтому это не «победитель». */
  won: boolean;
  lost: boolean;
  budget: number | null;
  quantityValue: number | null;
  busy: boolean;
  onReject: () => void;
  onUnreject: () => void;
  onAccept: () => void;
  onHistory: () => void;
  /** Снять выбор с выбранного предложения; без обработчика кнопки нет. */
  onUnaccept?: () => void;
  /** Открыть предложение в боковой панели. */
  onOpenOffer?: () => void;
  /** Открыть вкладку «Обсуждение» (чат с компанией) в боковой панели. */
  onOpenChat?: () => void;
  messagesCount?: number;
  hasUnreadMessages?: boolean;
  active?: boolean;
  /** Ссылка с названия на карточку товара; в примере на выдуманных данных её нет. */
  catalogLinks?: boolean;
  requestLabel?: string;
}) {
  const [rewardShown, setRewardShown] = useState(false);
  const termsText = offerTermsText(offer);
  const rejected = offer.status === "rejected";
  const reward = rewardText(offer.reward_kind, offer.reward_value, money);
  const initial = offer.company.name.trim().charAt(0).toUpperCase();
  const avatarTone = requestBadgeTone(offer.company.id);
  const dates = offerDates(offer);
  const totalText =
    offer.items.length > 1 ? offerTotalText(offer.items, money) : null;

  return (
    <article
      className={`flex h-full min-w-0 flex-col overflow-hidden rounded-[20px] border bg-white transition-[border-color,box-shadow] ${
        won
          ? "border-[#22A04B] shadow-[0_0_0_2px_rgba(34,160,75,0.12)]"
          : active
            ? "border-[#9CC0F5] shadow-[0_0_0_3px_rgba(11,99,229,0.10)]"
            : rejected
              ? "border-[#E4E7EC] opacity-80"
              : "border-[#E4E7EC] shadow-[0_1px_2px_rgba(16,24,40,0.03)] hover:border-[#BBD2F5]"
      }`}
    >
      <div
        className={`space-y-2 border-b border-[#EDF0F3] p-4 ${
          won
            ? "bg-[#F4FBF6]"
            : active
              ? "bg-[#F5F9FF]"
              : lost || rejected
                ? "bg-[#F7F9FC]"
                : "bg-white"
        }`}
      >
        <div className="flex min-w-0 items-center gap-3">
          <span
            className={`flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-[12px] font-extrabold ${avatarTone}`}
          >
            {offer.company.logo_url ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={offer.company.logo_url}
                alt=""
                className="size-full object-contain"
              />
            ) : (
              initial
            )}
          </span>
          <div className="min-w-0 flex-1">
            {onOpenOffer ? (
              <button
                type="button"
                onClick={onOpenOffer}
                className="text-left [overflow-wrap:anywhere] text-[15px] font-bold leading-tight text-[#14171F] transition-colors hover:text-[#0B63E5]"
              >
                {offer.company.name}
              </button>
            ) : (
              <p className="[overflow-wrap:anywhere] text-[15px] font-bold leading-tight text-[#14171F]">
                {offer.company.name}
              </p>
            )}
            <p className="mt-0.5 text-xs text-[#4B5563]">
              {plural(offer.items.length, "товар", "товара", "товаров")}
              {dates.arrived ? ` · ${dates.arrived}` : ""}
            </p>
          </div>
          {onOpenChat ? (
            <button
              type="button"
              onClick={onOpenChat}
              aria-label={`Обсуждение с ${offer.company.name}`}
              className="relative inline-flex min-h-11 items-center gap-1.5 rounded-[12px] border border-[#DCE3EE] bg-white px-2.5 text-xs font-bold text-[#14171F] transition-colors hover:bg-[#EEF1F5] pointer-fine:min-h-9"
            >
              <Icon name="chat" className="text-base text-[#374151]" />
              {messagesCount > 0 ? (
                <span className="tabular-nums">{messagesCount}</span>
              ) : (
                <span className="max-sm:sr-only">Чат</span>
              )}
              {hasUnreadMessages ? (
                <span className="size-2 rounded-full bg-[#0B63E5]" />
              ) : null}
            </button>
          ) : null}
          {won ? (
            <ProcPill tone="green">Выбрано</ProcPill>
          ) : rejected ? (
            <ProcPill tone="gray">Отклонено</ProcPill>
          ) : fresh && !closed ? (
            <ProcPill tone="blue">Новое</ProcPill>
          ) : null}
        </div>
        {requestLabel && (
          <p
            className="line-clamp-2 w-fit max-w-full rounded-lg bg-[#edf4fd] px-2.5 py-1 text-xs font-bold text-primary-dark [overflow-wrap:anywhere]"
            title={requestLabel}
          >
            {requestLabel}
          </p>
        )}
        {offer.is_changed || offer.changed_after_accept || offer.is_outdated ? (
          <div className="flex flex-wrap items-center gap-x-2">
            {offer.is_changed && (
              <button
                type="button"
                onClick={onHistory}
                aria-label={`История изменений, ${offer.changes_count}`}
                className="min-h-11 pointer-fine:min-h-7"
              >
                <ProcPill tone="amber">
                  Изменено{dates.changed ? ` ${dates.changed}` : ""} ›
                </ProcPill>
              </button>
            )}
            {offer.changed_after_accept && (
              <ProcPill tone="amber">Дополнено после выбора</ProcPill>
            )}
            {offer.is_outdated && (
              <ProcPill tone="gray">Заявка обновлена</ProcPill>
            )}
          </div>
        ) : null}
      </div>

      <div className="divide-y divide-gray-100">
        {offer.items.map((item, index) => (
          <OfferItemRow
            key={`${item.product_id ?? "c"}-${index}`}
            item={item}
            budget={budget}
            quantityValue={quantityValue}
            link={catalogLinks}
          />
        ))}
      </div>

      {totalText ? (
        <div className="flex items-baseline justify-between gap-3 border-t border-gray-100 bg-[#f8fafd] px-4 py-2.5 text-[13px]">
          <span className="text-neutral-text-secondary">
            Сумма ({plural(offer.items.length, "товар", "товара", "товаров")})
          </span>
          <b className="text-base font-bold tabular-nums text-neutral-text">
            {totalText}
          </b>
        </div>
      ) : null}

      <dl className="m-0 mt-auto grid min-w-0 grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5 border-t border-gray-100 p-4 text-[13px]">
        {offer.delivery_date ? (
          <Term label="Поставим">
            до {deadlineLabel(offer.delivery_date, new Date().getFullYear())}
          </Term>
        ) : null}
        {termsText ? (
          <Term label="Условия">
            <span className="whitespace-pre-line">{termsText}</span>
          </Term>
        ) : null}
        <Term label="Менеджер">
          {offer.manager_name},{" "}
          <a
            href={`tel:${offer.manager_phone}`}
            className="inline-flex min-h-11 max-w-full items-center whitespace-nowrap font-bold text-primary-dark pointer-fine:min-h-0 hover:underline"
          >
            {offer.manager_phone}
          </a>
        </Term>
        {reward ? (
          <Term label="Вознаграждение">
            {/* Скрыто по умолчанию: дизайнер может смотреть предложения при клиенте. */}
            {rewardShown ? <b className="mr-2 font-bold">{reward}</b> : null}
            <button
              type="button"
              onClick={() => setRewardShown((shown) => !shown)}
              aria-expanded={rewardShown}
              className="min-h-11 text-[13px] font-bold text-primary pointer-fine:min-h-0 md:hover:text-primary-dark"
            >
              {rewardShown ? "Скрыть" : "Показать"}
            </button>
          </Term>
        ) : null}
      </dl>

      {closed || (won && !onUnaccept) ? null : (
        <div
          className={`flex flex-wrap items-center gap-2 border-t p-3 ${
            won
              ? "justify-between border-green-200 bg-green-50/60"
              : "justify-end border-gray-100 bg-[#f7faff]"
          }`}
        >
          {won ? (
            <>
              <span className="flex items-center gap-1.5 px-1 text-xs font-semibold text-green-800">
                <Icon name="check_circle" className="text-base text-green-600" />
                Контакт передан компании
              </span>
              <button
                type="button"
                onClick={onUnaccept}
                disabled={busy}
                className={BTN_LINE}
              >
                Снять выбор
              </button>
            </>
          ) : rejected ? (
            <button
              type="button"
              onClick={onUnreject}
              disabled={busy}
              className={`${BTN_LINE} max-sm:flex-1`}
            >
              Вернуть
            </button>
          ) : (
            <>
              <button
                type="button"
                onClick={onReject}
                disabled={busy}
                className={`${BTN_LINE} max-sm:flex-1`}
              >
                Не подходит
              </button>
              <button
                type="button"
                onClick={onAccept}
                disabled={busy}
                className={`${BTN_PRIMARY} max-sm:flex-1`}
              >
                <Icon name="check" className="text-base" />
                Выбрать
              </button>
            </>
          )}
        </div>
      )}
    </article>
  );
}

function Term({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <>
      <dt className="text-neutral-text-secondary">{label}</dt>
      <dd className="m-0 min-w-0 [overflow-wrap:anywhere] text-neutral-text">
        {children}
      </dd>
    </>
  );
}

/** Строка товара предложения: фото, цена, скидка, изменение цены. Одна на карточку и панель проекта. */
export function OfferItemRow({
  item,
  budget,
  quantityValue,
  link,
}: {
  item: OfferItem;
  budget: number | null;
  quantityValue: number | null;
  link: boolean;
}) {
  const discount = discountText(item, money);
  const over = overBudget(item.final_price_kopecks, quantityValue, budget);
  const change = priceChange(item, item.previous, money);
  const [photoOpen, setPhotoOpen] = useState(false);
  const [imageFailed, setImageFailed] = useState(false);
  const photo = imageFailed ? null : item.image_url;
  const discounted =
    item.price_kopecks !== null &&
    item.final_price_kopecks !== null &&
    item.price_kopecks !== item.final_price_kopecks;
  const nameClass =
    "[overflow-wrap:anywhere] text-sm font-bold leading-snug text-neutral-text";
  // Сравнение вне `name={...}`: генератор карты считает значком любой литерал там.
  const raised = change?.dir === "up";

  return (
    <div className="flex min-w-0 items-start gap-3.5 p-3.5 sm:p-4">
      {item.kind === "custom" ? (
        <CustomCover
          files={item.files}
          className="size-16 shrink-0 rounded-xl border border-gray-100 bg-[#f4f7fa] sm:size-20"
        />
      ) : photo ? (
        <button
          type="button"
          aria-label={`Увеличить фото товара «${item.name}»`}
          onClick={() => setPhotoOpen(true)}
          className="flex size-16 shrink-0 cursor-zoom-in items-center justify-center overflow-hidden rounded-xl border border-gray-100 bg-[#f4f7fa] sm:size-20"
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={photo}
            alt=""
            loading="lazy"
            onError={() => setImageFailed(true)}
            className="size-full object-contain"
          />
        </button>
      ) : (
        <div
          aria-hidden="true"
          className="flex size-16 shrink-0 items-center justify-center rounded-xl border border-gray-100 bg-[#f4f7fa] text-gray-400 sm:size-20"
        >
          <Icon name="image" className="text-xl" />
        </div>
      )}
      {photo && (
        <Lightbox
          state={photoOpen ? { index: 0, images: [photo] } : null}
          onClose={() => setPhotoOpen(false)}
          onIndexChange={() => {}}
        />
      )}

      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <div className="min-w-0 flex-1">
            {item.kind === "custom" || !link ? (
              <p className={nameClass}>{item.name}</p>
            ) : item.is_live ? (
              <Link
                prefetch={false}
                href={`/expert/catalog/${item.product_id}`}
                className={`${nameClass} inline-flex min-h-11 items-start gap-1 transition-colors pointer-fine:min-h-0 md:hover:text-primary`}
              >
                {item.name}
                <Icon name="open_in_new" className="mt-0.5 shrink-0 text-sm text-neutral-text-secondary" />
              </Link>
            ) : (
              <p className={nameClass}>{item.name}</p>
            )}
          </div>

          <div className="flex shrink-0 items-baseline gap-1.5 whitespace-nowrap">
            {discounted ? (
              <s className="text-xs tabular-nums text-neutral-text-secondary">
                {money(item.price_kopecks)}
              </s>
            ) : null}
            <b className="text-base font-bold tracking-tight tabular-nums text-neutral-text sm:text-lg">
              {itemPriceText(item, money)}
            </b>
          </div>
        </div>

        {discount ||
        over !== null ||
        !item.is_live ||
        item.kind === "custom" ? (
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {item.kind === "custom" ? (
              <ProcPill tone="gray">Не из каталога</ProcPill>
            ) : null}
            {discount ? (
              <ProcPill tone="green">Скидка клиенту {discount}</ProcPill>
            ) : null}
            {!item.is_live ? (
              <ProcPill tone="gray">Снят с продажи</ProcPill>
            ) : null}
            {over !== null && item.is_live ? (
              <ProcPill tone="red">Выше бюджета на {money(over)}</ProcPill>
            ) : null}
          </div>
        ) : null}

        {change ? (
          <p
            className={`mt-1.5 flex items-center gap-1 text-xs font-bold ${
              raised ? "text-red-600" : "text-green-700"
            }`}
          >
            <Icon
              name={raised ? "arrow_upward" : "arrow_downward"}
              className="shrink-0 text-sm"
            />
            {change.text}
          </p>
        ) : null}

        {item.kind === "custom" ? (
          <CustomItemDetails
            description={item.description}
            files={item.files}
          />
        ) : null}

        {item.catalog_price_kopecks !== null ? (
          <p className="mt-1 text-xs text-neutral-text-secondary">
            Сейчас в каталоге {money(item.catalog_price_kopecks)}
          </p>
        ) : null}
      </div>
    </div>
  );
}
