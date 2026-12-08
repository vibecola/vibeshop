/**
 * Сегменты специалистов — типы и ручки справочника.
 *
 * Сегмент это группа, в которой специалист оказывает услуги («Премиум»,
 * «Стандарт»). Slug сервер собирает из названия сам (`generate_unique_slug`),
 * поэтому в форме его нет: поле, которое всё равно перепишут на сервере, врёт о
 * том, что его значение имеет силу.
 *
 * Предел названия — 120 символов, из `SegmentCreate`/`SegmentUpdate` в
 * `app/models/specialists.py`. Порядок хранится в `sort_order` и сохраняется
 * одним запросом на весь список.
 *
 * Клиентский модуль.
 */

import { apiFetch, errorFrom } from "./auth-client";

export type Segment = {
  id: number;
  slug: string;
  name: string;
  sort_order: number;
};

export const SEGMENT_NAME_MAX = 120;

const BASE = "/api/specialists/segments";

export async function fetchSegments(): Promise<Segment[]> {
  const res = await apiFetch(BASE);
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось загрузить сегменты."));
  const data = (await res.json()) as Segment[] | null;
  return Array.isArray(data) ? data : [];
}

export async function createSegment(name: string): Promise<Segment> {
  const res = await apiFetch(BASE, { method: "POST", body: { name } });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось добавить сегмент."));
  return (await res.json()) as Segment;
}

export async function renameSegment(id: number, name: string): Promise<Segment> {
  const res = await apiFetch(`${BASE}/${id}`, { method: "PATCH", body: { name } });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось сохранить сегмент."));
  return (await res.json()) as Segment;
}

export async function deleteSegment(id: number): Promise<void> {
  const res = await apiFetch(`${BASE}/${id}`, { method: "DELETE" });
  if (!res || !(res.ok || res.status === 204)) {
    throw new Error(await errorFrom(res, "Не удалось удалить сегмент."));
  }
}

/**
 * Новый порядок целиком.
 *
 * Позиция в массиве и есть `sort_order`: список отправляется весь, а не
 * «изменившиеся строки». Считать разницу на клиенте значило бы держать здесь
 * вторую копию правила «какой порядок сейчас на сервере».
 */
export async function reorderSegments(orderedIds: number[]): Promise<void> {
  const res = await apiFetch(`${BASE}/reorder`, {
    method: "PATCH",
    body: orderedIds.map((id, index) => ({ id, sort_order: index })),
  });
  if (!res || !(res.ok || res.status === 204)) {
    throw new Error(await errorFrom(res, "Не удалось сохранить порядок сегментов."));
  }
}

export function validateSegmentName(name: string): string | null {
  const trimmed = name.trim();
  if (!trimmed) return "Введите название сегмента.";
  if (trimmed.length > SEGMENT_NAME_MAX) {
    return `Название длиннее ${SEGMENT_NAME_MAX} символов сервер не примет.`;
  }
  return null;
}
