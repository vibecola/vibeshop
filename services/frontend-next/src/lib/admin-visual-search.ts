/**
 * Порог похожести фотопоиска — единственная настройка экрана
 * `/admin/visual-search`.
 *
 * Ручки две и обе живут в `admin_router` api-server
 * (`app/routers/admin.py`, модели — `app/models/visual_search.py`):
 * `GET/PUT /api/admin/visual-search/similarity-threshold`. Сервер принимает
 * `float` в диапазоне 0..100 и отвечает тем же объектом, что отдаёт на чтение.
 *
 * `updated_by` и `updated_at` сервер отдаёт, но экран их не показывает: так
 * было и в оригинале. Поля описаны здесь, чтобы разбор ответа не терял их
 * молча, когда экрану они понадобятся.
 */

import { apiFetch, errorFrom } from "./auth-client";

const ENDPOINT = "/api/admin/visual-search/similarity-threshold";

/** Значение, начиная с которого выдача практически схлопывается. */
export const HIGH_THRESHOLD = 95;

export type VisualSearchThreshold = {
  /** Минимальная cosine similarity в процентах: 0..100. */
  similarity_threshold_percent: number;
  updated_by: number | null;
  updated_at: string | null;
};

function parse(data: unknown): VisualSearchThreshold {
  const raw = data as Partial<VisualSearchThreshold> | null;
  const percent = Number(raw?.similarity_threshold_percent);
  // Не число — это не «ноль процентов», а сломанный ответ: с нулём экран
  // молча пообещал бы, что порога нет вовсе.
  if (!Number.isFinite(percent)) throw new Error("Сервер вернул настройку в неизвестном виде.");
  return {
    similarity_threshold_percent: percent,
    updated_by: raw?.updated_by ?? null,
    updated_at: raw?.updated_at ?? null,
  };
}

export async function fetchThreshold(): Promise<VisualSearchThreshold> {
  const response = await apiFetch(ENDPOINT);
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось загрузить настройку."));
  }
  return parse(await response.json().catch(() => null));
}

export async function saveThreshold(percent: number): Promise<VisualSearchThreshold> {
  const response = await apiFetch(ENDPOINT, {
    method: "PUT",
    body: { similarity_threshold_percent: percent },
  });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось сохранить порог."));
  }
  return parse(await response.json().catch(() => null));
}
