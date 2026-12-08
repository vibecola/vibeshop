"use client";

import { Icon, type IconName } from "@/components/icons";
import {
  ACTOR_KINDS,
  actorName,
  formatMoscow,
  type ActivityActorSummary,
} from "@/lib/activity";
import { plural } from "@/lib/format";

export type LoadState = "loading" | "ready" | "error";

export function DayHeader({ label }: { label: string }) {
  return (
    <h2 className="flex items-center gap-3 pt-1 text-[13px] font-bold text-neutral-text-secondary">
      {/* На телефоне «Сегодня, 28 сентября» вправе перенестись: без переноса
          линия справа сжималась в ноль, а подпись уезжала за край. */}
      <span className="md:whitespace-nowrap">{label}</span>
      <span aria-hidden className="h-px flex-1 bg-neutral-border" />
    </h2>
  );
}

export function Placeholder({
  icon,
  title,
  children,
}: {
  icon: IconName;
  title: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-12 text-center">
      <Icon name={icon} className="text-[34px] text-neutral-text-secondary" />
      <p className="text-sm font-medium text-neutral-text">{title}</p>
      {children}
    </div>
  );
}

export function Skeleton() {
  return (
    <div className="flex flex-col gap-3" aria-hidden>
      {[0, 1, 2, 3, 4].map((row) => (
        <div key={row} className="h-24 animate-pulse rounded-xl bg-[#f0f2f4]" />
      ))}
    </div>
  );
}

export function ActorsPanel({
  actors,
  state,
  onPick,
}: {
  actors: ActivityActorSummary[];
  state: LoadState;
  onPick: (id: number | null) => void;
}) {
  if (state === "loading") return <Skeleton />;
  if (state === "error") {
    return <Placeholder icon="cloud_off" title="Не удалось загрузить авторов действий." />;
  }
  if (actors.length === 0) {
    return <Placeholder icon="history" title="Событий пока нет" />;
  }

  return (
    <div className="flex flex-col gap-2">
      {actors.map((row) => {
        const key = `${row.actor.id ?? row.actor.label ?? row.actor.kind}`;
        const kind = ACTOR_KINDS.find((item) => item.value === row.actor.kind);
        return (
          <button
            key={key}
            data-testid="activity-actor"
            type="button"
            onClick={() => onPick(row.actor.id)}
            disabled={!row.actor.id}
            className="flex items-center gap-3 rounded-xl border border-neutral-border bg-white p-4 text-left shadow-sm transition-colors hover:bg-gray-50 disabled:cursor-default disabled:hover:bg-white"
          >
            <Icon name="person" className="text-xl text-neutral-text-secondary" />
            <span className="min-w-0 flex-1">
              <span className="block truncate font-bold text-neutral-text">
                {actorName(row.actor)}
              </span>
              <span className="block text-[13px] text-neutral-text-secondary">
                {kind ? kind.label : row.actor.kind}. Последнее:{" "}
                {formatMoscow(row.last_event_at)}
              </span>
            </span>
            <span className="shrink-0 text-sm font-bold text-neutral-text">
              {plural(row.events, "действие", "действия", "действий")}
            </span>
          </button>
        );
      })}
    </div>
  );
}
