"use client";

import Link from "next/link";

import { Icon, type IconName } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { actorName, formatMoscow, type ActivitySummary } from "@/lib/activity";
import { num, pluralWord } from "@/lib/format";

import type { SetFilters } from "./filters";

type Owner = NonNullable<ActivitySummary["owner"]>;

const OWNER: Record<Owner["kind"], { icon: IconName; title: string; hint: string }> = {
  company: {
    icon: "storefront",
    title: "Компания",
    hint: "Всё, что происходило с её товарами, профилем и импортом. Кто это делал, видно в каждой строке.",
  },
  specialist: {
    icon: "engineering",
    title: "Специалист",
    hint: "Всё, что происходило с его профилем, проектами и статьями. Кто это делал, видно в каждой строке.",
  },
  actor: {
    icon: "admin_panel_settings",
    title: "Автор",
    hint: "Всё, что этот человек сделал сам: в своём кабинете и в чужих профилях.",
  },
};

function ownerHref(owner: Owner): string | null {
  if (owner.kind === "company") return `/admin/companies/${owner.id}`;
  if (owner.kind === "specialist") return `/admin/specialists/${owner.id}`;
  return null;
}

/** Кого смотрим: имя, переход в профиль и два числа к отбору. */
export function OwnerHeader({
  owner,
  summary,
}: {
  owner: Owner;
  summary: ActivitySummary | null;
}) {
  const meta = OWNER[owner.kind];
  const href = ownerHref(owner);
  const name = owner.name || `${meta.title} #${owner.id}`;

  return (
    <section
      data-testid="activity-owner"
      className="flex flex-col gap-4 rounded-xl border border-neutral-border bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:px-5"
    >
      <div className="flex min-w-0 items-start gap-4">
        <span className="flex size-12 shrink-0 items-center justify-center rounded-xl bg-[#f0f2f4] text-neutral-text-secondary">
          <Icon name={meta.icon} className="text-[26px]" />
        </span>
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 className="text-xl font-bold leading-tight text-neutral-text">{name}</h2>
            {href ? (
              <Link
                href={href}
                className="inline-flex items-center gap-1 text-sm font-bold text-primary hover:underline"
              >
                Открыть карточку
                <Icon name="open_in_new" className="text-sm" />
              </Link>
            ) : null}
          </div>
          <p className="mt-0.5 text-[13px] text-neutral-text-secondary">
            {meta.title}, id {owner.id}. {meta.hint}
          </p>
        </div>
      </div>

      {summary ? (
        <dl className="flex shrink-0 gap-7 sm:ml-auto">
          <div>
            <dd className="text-[22px] font-bold leading-tight text-neutral-text">
              {num(summary.total)}
            </dd>
            <dt className="text-[13px] text-neutral-text-secondary">
              {pluralWord(summary.total, "действие", "действия", "действий")} в этом отборе
            </dt>
          </div>
          {summary.last_event_at ? (
            <div>
              <dd className="text-[22px] font-bold leading-tight text-neutral-text">
                {formatMoscow(summary.last_event_at).replace(" МСК", "")}
              </dd>
              <dt className="text-[13px] text-neutral-text-secondary">последнее, МСК</dt>
            </div>
          ) : null}
        </dl>
      ) : null}
    </section>
  );
}

/**
 * Колонка рядом с лентой: кто менял и что меняли. Нажатие на строку сужает
 * отбор, а не открывает новый экран: следующий вопрос обычно «а что именно
 * сделал вот он».
 */
export function SidePanel({
  owner,
  summary,
  onFilters,
  flat = false,
}: {
  owner: Owner;
  summary: ActivitySummary | null;
  onFilters: SetFilters;
  /**
   * Без рамок карточек: в шторке телефона колонка и так стоит на белой
   * поверхности, и карточка в карточке читалась бы как вложенный экран.
   */
  flat?: boolean;
}) {
  const toast = useToast();
  const max = Math.max(1, ...(summary?.entities ?? []).map((e) => e.count));
  const card = flat
    ? "border-t border-[#f0f2f4] pt-4 first:border-t-0 first:pt-0"
    : "rounded-xl border border-neutral-border bg-white p-4 shadow-sm";

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      toast("Ссылка скопирована", "success");
    } catch {
      toast("Не удалось скопировать ссылку", "error");
    }
  };

  return (
    <aside className="flex flex-col gap-4" aria-label="Сводка по отбору">
      {owner.kind !== "actor" ? (
        <section className={`flex flex-col gap-3 ${card}`}>
          <h3 className="font-bold text-neutral-text">Кто менял</h3>
          {summary && summary.actors.length > 0 ? (
            <ul className="flex flex-col">
              {summary.actors.map((row) => (
                <li
                  key={`${row.actor.id ?? row.actor.label ?? row.actor.kind}`}
                  className="border-t border-[#f0f2f4] first:border-t-0"
                >
                  <button
                    type="button"
                    disabled={!row.actor.id}
                    onClick={() => onFilters({ actor_user_id: row.actor.id })}
                    className="flex min-h-11 w-full items-center gap-2.5 text-left text-sm text-neutral-text hover:underline disabled:cursor-default disabled:hover:no-underline"
                  >
                    <Icon
                      name={row.actor.id ? "person" : "upload_file"}
                      className="text-lg text-neutral-text-secondary"
                    />
                    <span className="min-w-0 flex-1 truncate">{actorName(row.actor)}</span>
                    <span className="font-bold">{num(row.events)}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-neutral-text-secondary">
              {summary ? "Никто ничего не менял." : "Считаем…"}
            </p>
          )}
          {summary && summary.actors.some((row) => row.actor.id) ? (
            <p className="text-[13px] text-neutral-text-secondary">
              Нажмите на имя, чтобы оставить только его действия.
            </p>
          ) : null}
        </section>
      ) : null}

      <section className={`flex flex-col gap-3 ${card}`}>
        <h3 className="font-bold text-neutral-text">
          {owner.kind === "actor" ? "С чем работал" : "Что меняли"}
        </h3>
        {summary && summary.entities.length > 0 ? (
          <ul className="flex flex-col gap-2.5">
            {summary.entities.map((entity) => (
              <li key={entity.type}>
                <button
                  type="button"
                  onClick={() => onFilters({ entity_type: entity.type, entity_id: null })}
                  className="flex min-h-11 w-full flex-col justify-center gap-1 text-left text-sm text-neutral-text hover:underline"
                >
                  <span className="flex w-full justify-between gap-2">
                    <span>{entity.title}</span>
                    <span className="font-bold">{num(entity.count)}</span>
                  </span>
                  <span className="h-1.5 w-full overflow-hidden rounded-full bg-[#f0f2f4]">
                    <span
                      className="block h-full rounded-full bg-primary"
                      style={{ width: `${Math.max(2, (entity.count / max) * 100)}%` }}
                    />
                  </span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-neutral-text-secondary">
            {summary ? "В этом отборе ничего нет." : "Считаем…"}
          </p>
        )}
      </section>

      <button
        type="button"
        onClick={() => void copyLink()}
        className={`inline-flex h-10 items-center justify-center gap-2 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50 ${
          flat ? "h-11" : ""
        }`}
      >
        <Icon name="link" className="text-lg" />
        Скопировать ссылку на этот отбор
      </button>
    </aside>
  );
}
