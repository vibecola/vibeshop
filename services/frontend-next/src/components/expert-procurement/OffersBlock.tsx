"use client";

import { Icon } from "@/components/icons";
import { plural } from "@/lib/format";
import type { Offer, ProcurementThreadSummary, ProjectResponse } from "@/lib/procurement";
import { sortOffers } from "@/lib/procurement-logic";

import { OfferCard } from "./OfferCard";
import type { PanelTab } from "./OfferDiscussionPanel";
import { BTN_LINE } from "./ui";

export type OfferActionName = "accept" | "unaccept" | "reject" | "unreject";

/** Сколько карточек показывать сразу в одной группе, пока пользователь не раскрыл остальные. */
export const INITIAL_PER_GROUP = 4;

export type OfferEntry = {
  offer: Offer;
  requestId: number;
  requestText: string;
  requestLabel?: string;
  closed: boolean;
  budget: number | null;
};

export type CompanyGroup = {
  id: number;
  title: string;
  entries: OfferEntry[];
};

export function groupOffersByCompany(
  project: ProjectResponse,
  newIds: Set<number>,
): CompanyGroup[] {
  const groups = new Map<number, CompanyGroup>();
  for (const [index, request] of project.requests.entries()) {
    for (const offer of sortOffers(request.offers, newIds)) {
      const group = groups.get(offer.company.id) ?? {
        id: offer.company.id,
        title: offer.company.name,
        entries: [],
      };
      group.entries.push({
        offer,
        requestId: request.id,
        requestText: request.text,
        requestLabel: request.is_replaced
          ? "История заявки"
          : request.text,
        closed: request.is_closed || Boolean(request.is_replaced),
        budget: request.budget_kopecks,
      });
      groups.set(offer.company.id, group);
    }
  }
  return [...groups.values()];
}

export function OffersGrid({
  groupKey,
  entries,
  editable,
  newIds,
  busy,
  expandedLists,
  onToggleShowAll,
  onAct,
  onHistory,
  threads,
  activeOfferId,
  onOpenPanel,
}: {
  groupKey: string;
  entries: OfferEntry[];
  editable: boolean;
  newIds: Set<number>;
  busy: boolean;
  expandedLists: Set<string>;
  onToggleShowAll: (key: string) => void;
  onAct: (offer: Offer, action: OfferActionName, entry: OfferEntry) => void;
  onHistory: (offer: Offer) => void;
  threads?: Map<string, ProcurementThreadSummary>;
  activeOfferId?: number | null;
  onOpenPanel?: (entry: OfferEntry, tab: PanelTab) => void;
}) {
  const showAll = expandedLists.has(groupKey);
  const visible = showAll ? entries : entries.slice(0, INITIAL_PER_GROUP);
  const hiddenCount = entries.length - visible.length;

  return (
    <>
      <div
        className={`grid gap-3 ${
          visible.length > 1
            ? "@min-[630px]/offers:grid-cols-2"
            : "grid-cols-1"
        }`}
      >
        {visible.map((entry) => {
          const { offer, requestId, requestLabel, closed, budget } = entry;
          const thread = threads?.get(`${requestId}:${offer.company.id}`);
          return (
            <div key={offer.id} data-offer-id={offer.id} className="min-w-0 scroll-mt-24">
              <OfferCard
                offer={offer}
                requestLabel={requestLabel}
                budget={budget}
                quantityValue={null}
                busy={busy}
                closed={!editable || closed}
                fresh={newIds.has(offer.id) || offer.is_new}
                won={offer.status === "accepted"}
                lost={false}
                active={activeOfferId === offer.id}
                messagesCount={thread?.messages_count ?? 0}
                hasUnreadMessages={(thread?.unread_count ?? 0) > 0}
                onOpenOffer={
                  onOpenPanel ? () => onOpenPanel(entry, "offer") : undefined
                }
                onOpenChat={
                  onOpenPanel ? () => onOpenPanel(entry, "chat") : undefined
                }
                onAccept={() => onAct(offer, "accept", entry)}
                onUnaccept={() => onAct(offer, "unaccept", entry)}
                onReject={() => onAct(offer, "reject", entry)}
                onUnreject={() => onAct(offer, "unreject", entry)}
                onHistory={() =>
                  onOpenPanel ? onOpenPanel(entry, "history") : onHistory(offer)
                }
              />
            </div>
          );
        })}
      </div>
      {entries.length > INITIAL_PER_GROUP && (
        <div className="mt-3 flex justify-center">
          <button
            type="button"
            onClick={() => onToggleShowAll(groupKey)}
            className={BTN_LINE}
          >
            {hiddenCount > 0
              ? `Показать ещё ${hiddenCount}`
              : "Свернуть список"}
          </button>
        </div>
      )}
    </>
  );
}

export function CompanyOffersList({
  groups,
  editable,
  newIds,
  busy,
  collapsed,
  expandedLists,
  onToggleGroup,
  onToggleShowAll,
  onAct,
  onHistory,
  threads,
  activeOfferId,
  onOpenPanel,
}: {
  groups: CompanyGroup[];
  editable: boolean;
  newIds: Set<number>;
  busy: boolean;
  collapsed: Set<string>;
  expandedLists: Set<string>;
  onToggleGroup: (key: string) => void;
  onToggleShowAll: (key: string) => void;
  onAct: (offer: Offer, action: OfferActionName, entry: OfferEntry) => void;
  onHistory: (offer: Offer) => void;
  threads?: Map<string, ProcurementThreadSummary>;
  activeOfferId?: number | null;
  onOpenPanel?: (entry: OfferEntry, tab: PanelTab) => void;
}) {
  return (
    <div className="flex flex-col gap-4">
      {groups.map(({ id, title, entries }) => {
        const key = `companies:${id}`;
        const isCollapsed = collapsed.has(key);
        const acceptedCount = entries.filter(
          ({ offer }) => offer.status === "accepted",
        ).length;

        return (
          <section key={id} className="min-w-0">
            <button
              type="button"
              aria-expanded={!isCollapsed}
              onClick={() => onToggleGroup(key)}
              className="mb-3 flex min-h-11 w-full items-center justify-between gap-3 rounded-xl bg-[#f0f5fc] px-3.5 py-2.5 text-left transition-colors hover:bg-[#e7f0fc]"
            >
              <div className="min-w-0 flex-1">
                <h3 className="whitespace-pre-line text-base font-bold [overflow-wrap:anywhere]">
                  {title}
                </h3>
                <p className="mt-1 text-xs text-neutral-text-secondary">
                  {plural(entries.length, "предложение", "предложения", "предложений")}
                  {acceptedCount > 0 && ` · Выбрано ${acceptedCount}`}
                </p>
              </div>
              <Icon
                name="keyboard_arrow_down"
                className={`shrink-0 text-xl text-neutral-text-secondary transition-transform duration-fast ${
                  isCollapsed ? "" : "rotate-180"
                }`}
              />
            </button>

            {!isCollapsed && (
              <OffersGrid
                groupKey={key}
                entries={entries}
                editable={editable}
                newIds={newIds}
                busy={busy}
                expandedLists={expandedLists}
                onToggleShowAll={onToggleShowAll}
                onAct={onAct}
                onHistory={onHistory}
                threads={threads}
                activeOfferId={activeOfferId}
                onOpenPanel={onOpenPanel}
              />
            )}
          </section>
        );
      })}
    </div>
  );
}
