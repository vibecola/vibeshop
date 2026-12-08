/**
 * ИИ-генерация фото: типы ответов api-server и запросы админского экрана.
 *
 * Раздел живёт в двух сервисах сразу, и это не оплошность, а история: промпты,
 * цена и рубильник генерации — в `photo_generation`, минимальная сумма
 * пополнения и рубильник пополнения — в платежах. Экран один, потому что
 * человек приходит сюда с одним вопросом: «что сейчас доступно людям и почём».
 *
 * Типы держатся в соответствии с `app/models/photo_generation.py` и
 * `app/models/payments.py`: поле, объявленное там `| None`, здесь обязано быть
 * `| null`. Иначе не приехавший баланс молча превращается в ноль, а ноль на
 * этом экране означает «пора пополнять».
 *
 * Деньги везде в копейках, как на сервере, и переводятся в рубли ровно на
 * границе показа. Второй единицы измерения внутри экрана нет: цена, набранная
 * в рублях и сохранённая как копейки, — это ошибка в сто раз, и заметят её
 * пользователи.
 */

import { apiFetch } from "./auth-client";

const API = "/api/mobile/photo-generation";
const PAYMENTS_API = "/api/admin/payments/settings";

/** Комната, тип здания или стиль — всё, что стоит по обе стороны связки. */
export type GenerationOption = {
  id: number;
  name: string;
};

/**
 * Что вообще можно связать.
 *
 * Интерьер это комната и стиль интерьера, архитектура — тип здания и стиль
 * фасада. Наборы стилей у них разные, поэтому лежат порознь: один общий список
 * предложил бы «Скандинавский фасад» там, где его нет в справочнике.
 */
export type GenerationOptions = {
  rooms: GenerationOption[];
  interiorStyles: GenerationOption[];
  buildings: GenerationOption[];
  archStyles: GenerationOption[];
};

export const EMPTY_OPTIONS: GenerationOptions = {
  rooms: [],
  interiorStyles: [],
  buildings: [],
  archStyles: [],
};

export type GenerationDomain = "interior" | "architecture";

/** Связка «объект × стиль» с её промптом. */
export type PromptTemplate = {
  id: number;
  scope: string;
  room_id: number | null;
  building_type_id: number | null;
  style_id: number;
  prompt: string;
  is_active: boolean;
};

/** Базовый промпт: три штуки, ключи заданы сервером. */
export type PromptSettingKey = "base_interior" | "base_architecture" | "products_instruction";

export type BaseSettings = Record<PromptSettingKey, string>;

export const EMPTY_BASE: BaseSettings = {
  base_interior: "",
  base_architecture: "",
  products_instruction: "",
};

export const BASE_KEYS: PromptSettingKey[] = [
  "base_interior",
  "base_architecture",
  "products_instruction",
];

/** Настройки пополнения из сервиса платежей. */
export type TopupSettings = {
  topup_min_kopecks: number;
  topup_enabled: boolean;
};

/**
 * Себестоимость одной генерации у GPTunnel, в рублях.
 *
 * Число живёт здесь, потому что его нет нигде на сервере: баланс провайдера
 * тратится по его тарифу, а не по нашей цене для человека. Нужно оно ровно для
 * одной строки — «на сколько генераций хватит остатка», и без этой строки
 * баланс в рублях не отвечает на вопрос, ради которого на него смотрят.
 *
 * Поменяется тариф — строка соврёт, и узнать об этом можно будет только из
 * счёта провайдера. Поэтому она подписана «примерно» и стоит рядом с суммой, а
 * не вместо неё.
 */
export const GPTUNNEL_COST_PER_GENERATION = 16;

/**
 * Ниже этого остатка баланс показывается тревожным, в рублях.
 *
 * Это примерно тридцать генераций: столько уходит за день на средней неделе, и
 * запас в один день — это ровно то время, за которое успевают пополнить.
 */
export const LOW_BALANCE_RUB = 500;

async function readJson<T>(res: Response | null): Promise<T | null> {
  if (!res || !res.ok) return null;
  try {
    return (await res.json()) as T;
  } catch {
    return null;
  }
}

/** Текст отказа сервера, если он его прислал: он объясняет причину точнее. */
export async function errorText(
  res: Response | null,
  fallback: string,
): Promise<string> {
  if (!res) return "Сервер не отвечает. Проверьте соединение.";
  try {
    const data = (await res.json()) as { detail?: unknown };
    if (typeof data.detail === "string") return data.detail;
  } catch {
    /* тело не JSON — остаётся запасной текст */
  }
  return fallback;
}

/**
 * Сколько фото сгенерировали за сутки. `null` — спросить не удалось.
 *
 * Ноль здесь настоящий факт («сегодня не генерировали ни разу»), поэтому
 * молчание сервера обязано выглядеть иначе — прочерком.
 */
export async function loadGeneratedToday(): Promise<number | null> {
  const data = await readJson<{ generated_today: number }>(
    await apiFetch(`${API}/admin/stats`),
  );
  return data ? data.generated_today : null;
}

/** Баланс счёта у провайдера, в рублях. `null` — спросить не удалось. */
export async function loadGptunnelBalance(): Promise<number | null> {
  const data = await readJson<{ balance: number }>(
    await apiFetch(`${API}/admin/gptunnel-balance`),
  );
  if (!data || typeof data.balance !== "number") return null;
  return data.balance;
}

/** Один сбой связи с провайдером: от первой неудачной проверки до первой удачной. */
export type GptunnelIncident = {
  id: number;
  started_at: string;
  last_failed_at: string;
  /** `null` — сбой ещё идёт. */
  ended_at: string | null;
  failed_checks: number;
  reason: string;
  error: string;
};

/**
 * Связь с провайдером по данным фоновой проверки сервера.
 *
 * `unknown` — проверка на этом стенде не идёт (она включена только на проде)
 * или сервер только что запустился и ещё не успел спросить.
 */
export type GptunnelHealth = {
  status: "ok" | "down" | "unknown";
  checked_at: string | null;
  reason: string | null;
  error: string | null;
  interval_seconds: number;
  incidents: GptunnelIncident[];
};

/** Состояние связи с провайдером и журнал сбоев. `null` — спросить не удалось. */
export async function loadGptunnelHealth(): Promise<GptunnelHealth | null> {
  const data = await readJson<GptunnelHealth>(
    await apiFetch(`${API}/admin/gptunnel-health`),
  );
  if (!data || !Array.isArray(data.incidents)) return null;
  return data;
}

/** Сколько длился сбой: «меньше минуты», «5 мин», «2 ч 10 мин». */
export function incidentDuration(incident: GptunnelIncident): string {
  const end = incident.ended_at ? new Date(incident.ended_at).getTime() : Date.now();
  const minutes = Math.floor((end - new Date(incident.started_at).getTime()) / 60000);
  if (!Number.isFinite(minutes) || minutes < 1) return "меньше минуты";
  if (minutes < 60) return `${minutes} мин`;
  return `${Math.floor(minutes / 60)} ч ${minutes % 60} мин`;
}

type OptionsResponse = {
  interior?: { rooms?: GenerationOption[]; styles?: GenerationOption[] };
  architecture?: {
    building_types?: GenerationOption[];
    facade_styles?: GenerationOption[];
  };
};

export async function loadOptions(): Promise<GenerationOptions | null> {
  const data = await readJson<OptionsResponse>(await apiFetch(`${API}/options`));
  if (!data) return null;
  return {
    rooms: data.interior?.rooms ?? [],
    interiorStyles: data.interior?.styles ?? [],
    buildings: data.architecture?.building_types ?? [],
    archStyles: data.architecture?.facade_styles ?? [],
  };
}

export async function loadBaseSettings(): Promise<BaseSettings | null> {
  const list = await readJson<{ key: string; value: string | null }[]>(
    await apiFetch(`${API}/admin/prompt-settings`),
  );
  if (!list) return null;
  const settings: BaseSettings = { ...EMPTY_BASE };
  for (const row of list) {
    if ((BASE_KEYS as string[]).includes(row.key)) {
      settings[row.key as PromptSettingKey] = row.value ?? "";
    }
  }
  return settings;
}

/** Один базовый промпт. Сохраняются они по одному: ручка принимает один ключ. */
export async function saveBaseSetting(
  key: PromptSettingKey,
  value: string,
): Promise<string> {
  const res = await apiFetch(`${API}/admin/prompt-settings/${key}`, {
    method: "PUT",
    body: { value },
  });
  if (!res || !res.ok) throw new Error(await errorText(res, "Не удалось сохранить промпт"));
  const saved = (await res.json()) as { value: string };
  return saved.value;
}

export async function loadTemplates(): Promise<PromptTemplate[] | null> {
  return readJson<PromptTemplate[]>(await apiFetch(`${API}/admin/prompt-templates`));
}

export type TemplateDraft = {
  scope: GenerationDomain;
  subjectId: number | null;
  styleId: number | null;
  prompt: string;
  is_active: boolean;
};

export async function createTemplate(draft: TemplateDraft): Promise<PromptTemplate> {
  const body: Record<string, unknown> = {
    scope: draft.scope,
    style_id: draft.styleId,
    prompt: draft.prompt,
    is_active: draft.is_active,
  };
  // Сервер отвергает лишнее поле: `room_id` при архитектуре и наоборот.
  if (draft.scope === "interior") body.room_id = draft.subjectId;
  else body.building_type_id = draft.subjectId;

  const res = await apiFetch(`${API}/admin/prompt-templates`, { method: "POST", body });
  if (!res || !res.ok) throw new Error(await errorText(res, "Не удалось создать связку"));
  return (await res.json()) as PromptTemplate;
}

/**
 * Правка связки. Меняются только промпт и признак «активна»: объект и стиль
 * `PromptTemplateUpdateRequest` не принимает вовсе, и это верно — связка с
 * другой парой это другая связка.
 */
export async function updateTemplate(
  templateId: number,
  patch: { prompt?: string; is_active?: boolean },
): Promise<PromptTemplate> {
  const res = await apiFetch(`${API}/admin/prompt-templates/${templateId}`, {
    method: "PATCH",
    body: patch,
  });
  if (!res || !res.ok) throw new Error(await errorText(res, "Не удалось сохранить связку"));
  return (await res.json()) as PromptTemplate;
}

export async function deleteTemplate(templateId: number): Promise<void> {
  const res = await apiFetch(`${API}/admin/prompt-templates/${templateId}`, {
    method: "DELETE",
  });
  if (!res || !res.ok) throw new Error(await errorText(res, "Не удалось удалить связку"));
}

/** Цена одного фото для человека, в копейках. `null` — спросить не удалось. */
export async function loadPrice(): Promise<number | null> {
  const data = await readJson<{ price: number }>(await apiFetch(`${API}/admin/price`));
  return data ? data.price : null;
}

export async function savePrice(kopecks: number): Promise<number> {
  const res = await apiFetch(`${API}/admin/price`, {
    method: "PUT",
    body: { price: kopecks },
  });
  if (!res || !res.ok) throw new Error(await errorText(res, "Не удалось обновить цену"));
  const saved = (await res.json()) as { price: number };
  return saved.price;
}

/** Рубильник генерации. `null` — спросить не удалось. */
export async function loadGenerationEnabled(): Promise<boolean | null> {
  const data = await readJson<{ generation_enabled: boolean }>(
    await apiFetch(`${API}/admin/settings`),
  );
  return data ? data.generation_enabled : null;
}

export async function saveGenerationEnabled(enabled: boolean): Promise<boolean> {
  const res = await apiFetch(`${API}/admin/settings`, {
    method: "PUT",
    body: { generation_enabled: enabled },
  });
  if (!res || !res.ok)
    throw new Error(await errorText(res, "Не удалось изменить настройку"));
  const saved = (await res.json()) as { generation_enabled: boolean };
  return saved.generation_enabled;
}

/** Пополнение: минимум и рубильник. `null` — спросить не удалось. */
export async function loadTopupSettings(): Promise<TopupSettings | null> {
  return readJson<TopupSettings>(await apiFetch(PAYMENTS_API));
}

/**
 * Частичное обновление: шлём только то, что меняем.
 *
 * Отправить оба поля разом значило бы записать рубильник значением, которое мы
 * прочитали минуту назад, — и молча вернуть пополнение, выключенное в соседней
 * вкладке.
 */
export async function saveTopupSettings(
  patch: { topup_min_kopecks?: number; topup_enabled?: boolean },
): Promise<TopupSettings> {
  const res = await apiFetch(PAYMENTS_API, { method: "PUT", body: patch });
  if (!res || !res.ok)
    throw new Error(await errorText(res, "Не удалось обновить настройки пополнения"));
  return (await res.json()) as TopupSettings;
}

/** Название объекта связки: комната или тип здания. */
export function subjectName(
  template: PromptTemplate,
  options: GenerationOptions,
): string {
  if (template.scope === "interior") {
    const room = options.rooms.find((r) => r.id === template.room_id);
    return room ? room.name : `Комната #${template.room_id}`;
  }
  const building = options.buildings.find((b) => b.id === template.building_type_id);
  return building ? building.name : `Тип #${template.building_type_id}`;
}

export function styleName(
  template: PromptTemplate,
  options: GenerationOptions,
): string {
  const list =
    template.scope === "interior" ? options.interiorStyles : options.archStyles;
  const style = list.find((s) => s.id === template.style_id);
  return style ? style.name : `Стиль #${template.style_id}`;
}

export function templateTitle(
  template: PromptTemplate,
  options: GenerationOptions,
): string {
  return `${subjectName(template, options)} × ${styleName(template, options)}`;
}

export function domainLabel(scope: string): string {
  return scope === "interior" ? "Интерьер" : "Архитектура";
}

/** Объекты и стили выбранного вида: ими заполняются оба выпадающих списка. */
export function subjectsFor(
  scope: GenerationDomain,
  options: GenerationOptions,
): GenerationOption[] {
  return scope === "interior" ? options.rooms : options.buildings;
}

export function stylesFor(
  scope: GenerationDomain,
  options: GenerationOptions,
): GenerationOption[] {
  return scope === "interior" ? options.interiorStyles : options.archStyles;
}

/**
 * Итоговый промпт, как он уйдёт в модель.
 *
 * Порядок сборки повторяет серверный: базовый промпт вида, потом промпт
 * связки, потом инструкция про товары. Пустые части выпадают: пустая строка
 * между абзацами читается как потерянный кусок.
 */
export function buildPreview(
  template: PromptTemplate,
  base: BaseSettings,
): string {
  const head =
    template.scope === "interior" ? base.base_interior : base.base_architecture;
  return [head, template.prompt, base.products_instruction]
    .filter((part) => part && part.trim())
    .join("\n\n");
}
