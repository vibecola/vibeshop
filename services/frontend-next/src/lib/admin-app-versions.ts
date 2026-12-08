/**
 * Версии мобильного приложения — типы, ручки и правила проверки порогов.
 *
 * Источник: `app/routers/admin_app_versions.py` и `app/models/app_version.py`
 * в api-server. Роутер подключён в `build_v1`, то есть путь есть и под
 * `/api/v1/admin/app-versions`, и под `/api/admin/app-versions`. Берём второй:
 * веб деплоится вместе с бэком, и закреплять версию имеет смысл только ради
 * установленных сборок приложения. Оригинал ходил в `/api/v1`, и это
 * единственное расхождение адреса.
 *
 * Это НЕ те же данные, что у `/admin/app-installs` (`lib/app-installs.ts`).
 * Там отчёт сервиса аналитики по постбэкам AppMetrica: сколько раз приложение
 * поставили. Здесь — настройки обновления, которые приложение спрашивает на
 * старте. Общей таблицы и общих типов у них нет.
 *
 * Три порога и их смысл (проверяет их сервер, `app/services/app_versions.py`):
 *  * `latest_version` — что приложение предложит поставить;
 *  * `warn_below_version` — версии строго ниже получают `deprecated_soon`,
 *    работать при этом продолжают;
 *  * `block_below_version` — версии строго ниже получают `update_required` и
 *    без обновления в приложение не попадают.
 *
 * Пустая строка и `null` для сервера одно и то же: валидатор
 * `AppVersionSettingsUpdate` сам приводит `""` к `null`, и это его способ
 * снять порог. Поэтому выключенный переключатель отправляет `null`, а не
 * пропускает поле.
 */

import { apiFetch, errorFrom } from "./auth-client";

const ENDPOINT = "/api/admin/app-versions";

export const PLATFORMS = ["ios", "android"] as const;
export type Platform = (typeof PLATFORMS)[number];

export const PLATFORM_NAMES: Record<Platform, string> = {
  ios: "iOS",
  android: "Android",
};

/** Потолок «что нового» — тот же, что в `AppVersionSettingsUpdate.release_notes`. */
export const NOTES_LIMIT = 5000;

/** Формат версии — копия `_VERSION_RE` из `app/models/app_version.py`. */
const VERSION_RE = /^\d+\.\d+\.\d+$/;

export type AppVersionSettings = {
  platform: Platform;
  latest_version: string | null;
  release_notes: string | null;
  warn_below_version: string | null;
  block_below_version: string | null;
  updated_by: number | null;
  updated_at: string | null;
};

/** Что уходит в PATCH: ровно четыре поля, которыми управляет экран. */
export type AppVersionForm = {
  latest_version: string | null;
  release_notes: string | null;
  warn_below_version: string | null;
  block_below_version: string | null;
};

/** Пустая строка и пробелы — это «поле не заполнено», то есть `null`. */
export function normalize(value: string): string | null {
  return value.trim() || null;
}

export function sameForm(a: AppVersionForm, b: AppVersionForm): boolean {
  return (
    a.latest_version === b.latest_version &&
    a.release_notes === b.release_notes &&
    a.warn_below_version === b.warn_below_version &&
    a.block_below_version === b.block_below_version
  );
}

export function formOf(settings: AppVersionSettings): AppVersionForm {
  return {
    latest_version: settings.latest_version,
    release_notes: settings.release_notes,
    warn_below_version: settings.warn_below_version,
    block_below_version: settings.block_below_version,
  };
}

/** X.Y.Z по числам, а не строкой: «1.10.0» строкой меньше «1.9.0». */
export function compareVersions(left: string, right: string): number {
  const a = left.split(".").map(Number);
  const b = right.split(".").map(Number);
  for (let i = 0; i < 3; i += 1) {
    if (a[i] !== b[i]) return a[i] - b[i];
  }
  return 0;
}

export type FieldName = keyof AppVersionForm;

export type ValidationError = { field: FieldName; message: string };

/**
 * Проверка порогов перед отправкой.
 *
 * Те же три правила, что у `_validate_order` в
 * `app/services/app_versions.py`: сервер остаётся единственной властью и
 * ответит 400, если экран пропустит. Здесь они повторены не ради защиты, а
 * ради места ошибки: ответ сервера приходит одной строкой на всю форму, и
 * человеку негде увидеть, какое из трёх полей он ввёл не так.
 *
 * `warnEnabled` и `blockEnabled` — состояние переключателей: включённый
 * переключатель с пустым полем это незаконченная правка, а не «порога нет».
 */
export function validate(
  form: AppVersionForm,
  warnEnabled: boolean,
  blockEnabled: boolean,
): ValidationError | null {
  const format: Array<[FieldName, string]> = [
    ["latest_version", "Версия"],
    ["warn_below_version", "Версия предупреждения"],
    ["block_below_version", "Версия блокировки"],
  ];
  for (const [field, label] of format) {
    const value = form[field];
    if (value && !VERSION_RE.test(value)) {
      return { field, message: `${label} должна быть в формате X.Y.Z, например 1.4.0.` };
    }
  }

  if (
    form.warn_below_version &&
    form.latest_version &&
    compareVersions(form.warn_below_version, form.latest_version) > 0
  ) {
    return {
      field: "warn_below_version",
      message: "Порог предупреждения не может быть выше актуальной версии.",
    };
  }
  if (
    form.block_below_version &&
    form.warn_below_version &&
    compareVersions(form.block_below_version, form.warn_below_version) > 0
  ) {
    return {
      field: "block_below_version",
      message: "Порог блокировки не может быть выше порога предупреждения.",
    };
  }
  if (
    form.block_below_version &&
    form.latest_version &&
    compareVersions(form.block_below_version, form.latest_version) > 0
  ) {
    return {
      field: "block_below_version",
      message: "Порог блокировки не может быть выше актуальной версии.",
    };
  }
  if (warnEnabled && !form.warn_below_version) {
    return { field: "warn_below_version", message: "Укажите версию для предупреждения." };
  }
  if (blockEnabled && !form.block_below_version) {
    return { field: "block_below_version", message: "Укажите версию для блокировки." };
  }
  return null;
}

function parse(data: unknown, fallbackPlatform: Platform): AppVersionSettings {
  const raw = data as Partial<AppVersionSettings> | null;
  return {
    platform: raw?.platform ?? fallbackPlatform,
    latest_version: raw?.latest_version ?? null,
    release_notes: raw?.release_notes ?? null,
    warn_below_version: raw?.warn_below_version ?? null,
    block_below_version: raw?.block_below_version ?? null,
    updated_by: raw?.updated_by ?? null,
    updated_at: raw?.updated_at ?? null,
  };
}

/** Обе платформы разом. Отсутствие одной из них — сломанный ответ, а не пустая настройка. */
export async function fetchSettings(): Promise<Record<Platform, AppVersionSettings>> {
  const response = await apiFetch(ENDPOINT);
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось загрузить настройки."));
  }
  const data = (await response.json().catch(() => null)) as {
    items?: Array<Partial<AppVersionSettings>>;
  } | null;
  const items = Array.isArray(data?.items) ? data.items : [];

  const out = {} as Record<Platform, AppVersionSettings>;
  for (const platform of PLATFORMS) {
    const found = items.find((item) => item?.platform === platform);
    if (!found) throw new Error(`Сервер не прислал настройки ${PLATFORM_NAMES[platform]}.`);
    out[platform] = parse(found, platform);
  }
  return out;
}

export async function saveSettings(
  platform: Platform,
  form: AppVersionForm,
): Promise<AppVersionSettings> {
  const response = await apiFetch(`${ENDPOINT}/${platform}`, {
    method: "PATCH",
    body: form,
  });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось сохранить настройки."));
  }
  return parse(await response.json().catch(() => null), platform);
}
