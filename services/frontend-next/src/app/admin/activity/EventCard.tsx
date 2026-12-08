"use client";

import Link from "next/link";

import { Icon } from "@/components/icons";
import { timeLabel } from "@/lib/activity-period";
import {
  actorName,
  entityHref,
  formatMoscow,
  SOURCE_LABELS,
  type ActivityEvent,
} from "@/lib/activity";

import type { SetFilters } from "./filters";

/**
 * Кнопки-ссылки в строке под заголовком: автор, владелец, история объекта.
 * На телефоне это чипы ростом 36px с рамкой — голый текст в 13px давал цель
 * в 18px, и попадали в него через раз. На широком экране остаются текстом с
 * подчёркиванием, как было.
 */
const LINK_CHIP =
  "inline-flex h-9 items-center gap-1.5 rounded-lg border border-neutral-border px-2.5 transition-colors active:bg-[#f0f2f4] md:h-auto md:rounded-none md:border-0 md:px-0 md:hover:underline";

/**
 * Одно событие. Автор и владелец кликабельны: это самый частый следующий
 * вопрос после «что случилось».
 *
 * Время короткое: дату несёт заголовок дня над карточками, полная дата лежит
 * в подсказке.
 */
export function EventCard({
  event,
  onFilters,
  hideOwner = false,
}: {
  event: ActivityEvent;
  onFilters: SetFilters;
  /** Лента уже отобрана по этому владельцу: повторять его в каждой строке незачем. */
  hideOwner?: boolean;
}) {
  const href = entityHref(event.entity);
  const owner = event.company ?? event.specialist;
  const ownerKey = event.company ? "company_id" : "specialist_id";
  // Значок по типу владельца: витрина у компании, человек у специалиста.
  // Один на оба означал бы, что строка врёт про половину событий.
  const ownerIcon = event.company ? "storefront" : "engineering";
  const sourceLabel = SOURCE_LABELS[event.source] ?? event.source;
  const changes = readChanges(event.metadata);
  const extra = readExtra(event.metadata);
  const jobId = typeof event.metadata.job_id === "string" ? event.metadata.job_id : null;
  // Поля, у которых пары значений нет: они не в белом списке сервера. Их надо
  // назвать отдельно, иначе правка названия рядом с правкой цены пропадает с
  // экрана совсем, и событие читается как «поменяли только цену».
  const rest = readFields(event.metadata).filter(
    (field) => !changes.some((change) => change.field === field),
  );

  return (
    <article
      data-testid="activity-event"
      className="rounded-xl border border-neutral-border bg-white p-4 shadow-sm"
    >
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="font-bold text-neutral-text">{event.action_title}</span>
        <span className="text-neutral-text-secondary">{event.entity.type_title}</span>
        {event.entity.id ? (
          href ? (
            <Link
              href={href}
              // Ростом с чип на телефоне; в строке с заголовком остаётся текстом.
              className="inline-flex min-h-9 items-center gap-1 font-bold text-primary hover:underline md:min-h-0"
            >
              {event.entity.title || `#${event.entity.id}`}
              <Icon name="open_in_new" className="text-sm" />
            </Link>
          ) : (
            <span className="font-bold text-neutral-text">
              {event.entity.title || `#${event.entity.id}`}
            </span>
          )
        ) : null}
        <time
          dateTime={event.created_at}
          title={formatMoscow(event.created_at)}
          className="ml-auto text-[13px] text-neutral-text-secondary"
        >
          {timeLabel(event.created_at)}
        </time>
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[13px] md:gap-x-3 md:gap-y-1">
        <button
          type="button"
          onClick={() => onFilters({ actor_user_id: event.actor.id })}
          disabled={!event.actor.id}
          className={`${LINK_CHIP} font-bold text-neutral-text disabled:cursor-default disabled:border-transparent disabled:px-0 disabled:hover:no-underline`}
        >
          <Icon
            name={event.actor.id ? "person" : "upload_file"}
            className="text-base text-neutral-text-secondary"
          />
          {actorName(event.actor)}
        </button>

        <span className="inline-flex h-7 items-center rounded-md bg-[#f0f2f4] px-2 text-neutral-text-secondary md:h-auto md:py-0.5">
          {sourceLabel}
        </span>

        {owner && !hideOwner ? (
          <button
            type="button"
            onClick={() => onFilters({ [ownerKey]: owner.id })}
            className={`${LINK_CHIP} text-neutral-text-secondary`}
          >
            <Icon name={ownerIcon} className="text-base" />
            {owner.name || `#${owner.id}`}
          </button>
        ) : null}

        {event.entity.id ? (
          <button
            type="button"
            onClick={() =>
              onFilters({ entity_type: event.entity.type, entity_id: event.entity.id })
            }
            className={`${LINK_CHIP} text-neutral-text-secondary`}
          >
            <Icon name="history" className="text-base" />
            Вся история объекта
          </button>
        ) : null}

        {jobId ? (
          <button
            type="button"
            // С компанией вместе: по ней у журнала есть индекс, а по задаче нет.
            onClick={() => onFilters({ job_id: jobId, company_id: event.company?.id ?? null })}
            className={`${LINK_CHIP} text-neutral-text-secondary`}
          >
            <Icon name="upload_file" className="text-base" />
            Все изменения этой задачи
          </button>
        ) : null}
      </div>

      {changes.length > 0 ? (
        <dl className="mt-3 flex flex-col gap-1 rounded-lg bg-[#f8f9fa] p-3 text-[13px]">
          {changes.map(({ field, before, after }) => (
            <div key={field} className="flex flex-wrap items-baseline gap-2">
              <dt className="font-bold text-neutral-text">{field}</dt>
              <dd className="flex items-center gap-2 text-neutral-text-secondary">
                <span className="line-through">{before}</span>
                <Icon name="arrow_forward" className="text-sm" />
                <span className="font-bold text-neutral-text">{after}</span>
              </dd>
            </div>
          ))}
        </dl>
      ) : null}

      {rest.length > 0 ? (
        <p className="mt-3 text-[13px] text-neutral-text-secondary">
          Поля: <span className="text-neutral-text">{rest.join(", ")}</span>
        </p>
      ) : null}

      {extra.length > 0 || event.ip ? (
        <details className="group mt-3">
          <summary className="inline-flex cursor-pointer items-center gap-1 text-[13px] font-bold text-neutral-text-secondary">
            <Icon
              name="keyboard_arrow_down"
              className="text-base transition-transform group-open:rotate-180"
            />
            Подробности
          </summary>
          <dl className="mt-2 flex flex-col gap-1 text-[13px] text-neutral-text-secondary">
            {extra.map(({ key, value }) => (
              <div key={key} className="flex flex-wrap gap-2">
                <dt className="font-bold text-neutral-text">{key}</dt>
                <dd>{value}</dd>
              </div>
            ))}
            {event.ip ? (
              <div className="flex flex-wrap gap-2">
                <dt className="font-bold text-neutral-text">Адрес</dt>
                <dd>{event.ip}</dd>
              </div>
            ) : null}
            {event.user_agent ? (
              <div className="flex flex-wrap gap-2">
                <dt className="font-bold text-neutral-text">Клиент</dt>
                <dd className="break-all">{event.user_agent}</dd>
              </div>
            ) : null}
          </dl>
        </details>
      ) : null}
    </article>
  );
}

/**
 * `metadata.changes` — пары «было, стало» по белому списку полей на сервере.
 * Значения приводятся к строке здесь: в JSONB лежат булевы, числа и `null`, а
 * «ничего» на экране должно читаться словом, а не пустотой.
 */
function readChanges(
  metadata: Record<string, unknown>,
): { field: string; before: string; after: string }[] {
  const changes = metadata.changes;
  if (!changes || typeof changes !== "object") return [];
  return Object.entries(changes as Record<string, unknown>)
    .filter(([, pair]) => Array.isArray(pair) && pair.length === 2)
    .map(([field, pair]) => {
      const [before, after] = pair as [unknown, unknown];
      return { field, before: readable(before), after: readable(after) };
    });
}

function readFields(metadata: Record<string, unknown>): string[] {
  const fields = metadata.fields;
  return Array.isArray(fields) ? fields.map(String) : [];
}

/** Всё прочее из metadata, кроме двух разобранных выше ключей. */
function readExtra(metadata: Record<string, unknown>): { key: string; value: string }[] {
  return Object.entries(metadata)
    .filter(([key]) => key !== "changes" && key !== "fields")
    .map(([key, value]) => ({ key, value: readable(value) }));
}

function readable(value: unknown): string {
  if (value === null || value === undefined) return "не задано";
  if (typeof value === "boolean") return value ? "да" : "нет";
  if (Array.isArray(value)) return value.length ? value.map(readable).join(", ") : "пусто";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}
