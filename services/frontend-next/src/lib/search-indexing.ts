/**
 * Показ профиля специалиста в поисковиках («паутина», этап 0).
 *
 * Профиль с ФИО и фото на открытой странице сайта — распространение
 * персональных данных (152-ФЗ ст. 10.1), на него нужно отдельное согласие. По
 * умолчанию его нет. Текст согласия и его версию отдаёт api-server: согласие
 * действует на тот текст, который человек видел, и сервер отклоняет
 * включение с устаревшей версией.
 */

import { apiFetch, errorFrom } from "./auth-client";

const SEARCH_INDEXING_URL = "/api/specialists/me/search-indexing";

export type SearchIndexing = {
  enabled: boolean;
  since: string | null;
  consent_version: string;
  consent_text: string;
};

type Result = { ok: true; value: SearchIndexing } | { ok: false; error: string };

export async function loadSearchIndexing(): Promise<Result> {
  const response = await apiFetch(SEARCH_INDEXING_URL);
  if (!response || !response.ok) {
    return { ok: false, error: await errorFrom(response, "Не удалось загрузить настройку") };
  }
  const value = (await response.json().catch(() => null)) as SearchIndexing | null;
  return value ? { ok: true, value } : { ok: false, error: "Не удалось загрузить настройку" };
}

export async function saveSearchIndexing(enabled: boolean, consentVersion: string): Promise<Result> {
  const response = await apiFetch(SEARCH_INDEXING_URL, {
    method: "PUT",
    body: { enabled, consent_version: consentVersion },
  });
  if (!response || !response.ok) {
    return { ok: false, error: await errorFrom(response, "Не удалось сохранить настройку") };
  }
  const value = (await response.json().catch(() => null)) as SearchIndexing | null;
  return value ? { ok: true, value } : { ok: false, error: "Не удалось сохранить настройку" };
}
