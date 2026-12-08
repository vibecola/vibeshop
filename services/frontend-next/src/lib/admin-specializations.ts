/**
 * Специализации специалистов — типы и ручки справочника.
 *
 * У специализации есть роль: она принадлежит либо мастеру, либо эксперту. Ролей
 * в api-server ровно две (`SpecialistRole`), и третьей быть не может: значение
 * приезжает enum'ом, а не строкой. Комментарий в оригинале числил роль
 * «designer» — такой роли нет ни в модели, ни в базе.
 *
 * Пределы полей — из `SpecializationCreate`: название 200 символов, описание
 * 1000. Slug у специализации сервер собирает сам при изменении названия.
 *
 * Клиентский модуль.
 */

import { apiFetch, errorFrom } from "./auth-client";

export type SpecialistRole = "master" | "expert";

export type Specialization = {
  id: number;
  name: string;
  role: SpecialistRole;
  description: string | null;
};

export const SPECIALIZATION_NAME_MAX = 200;
export const SPECIALIZATION_DESCRIPTION_MAX = 1000;

/** Подписи ролей и их вид в списке. Одно место на фильтр, строку и форму. */
export const ROLES: {
  value: SpecialistRole;
  label: string;
  icon: string;
  tone: "amber" | "violet";
  hint: string;
}[] = [
  {
    value: "master",
    label: "Мастер",
    icon: "engineering",
    tone: "amber",
    hint: "Ремонт, монтаж, отделка",
  },
  {
    value: "expert",
    label: "Эксперт",
    icon: "palette",
    tone: "violet",
    hint: "Дизайн интерьера, подбор",
  },
];

export function roleMeta(role: SpecialistRole) {
  return ROLES.find((item) => item.value === role) ?? ROLES[0];
}

const BASE = "/api/specializations";

export async function fetchSpecializations(): Promise<Specialization[]> {
  const res = await apiFetch(`${BASE}/`);
  if (!res || !res.ok) {
    throw new Error(await errorFrom(res, "Не удалось загрузить специализации."));
  }
  const data = (await res.json()) as Specialization[] | null;
  return Array.isArray(data) ? data : [];
}

export type SpecializationPayload = {
  name: string;
  role: SpecialistRole;
  description: string | null;
};

export async function createSpecialization(
  payload: SpecializationPayload,
): Promise<Specialization> {
  const res = await apiFetch(`${BASE}/`, { method: "POST", body: payload });
  if (!res || !res.ok) {
    throw new Error(await errorFrom(res, "Не удалось создать специализацию."));
  }
  return (await res.json()) as Specialization;
}

/**
 * Правка отправляет все три поля, и стёртое описание уезжает пустой строкой.
 *
 * `update_specialization` в api-server переносит поле, только если оно **не
 * None**: `null` там означает «не трогать», а не «стереть». Поэтому стереть
 * описание, послав `null`, нельзя — в оригинале пустое описание в тело не
 * клали вовсе, и человек стирал текст, сохранял и видел прежнее. Пустая строка
 * проходит проверку `is not None` и записывается.
 */
export async function updateSpecialization(
  id: number,
  payload: SpecializationPayload,
): Promise<Specialization> {
  const res = await apiFetch(`${BASE}/${id}`, { method: "PATCH", body: payload });
  if (!res || !res.ok) {
    throw new Error(await errorFrom(res, "Не удалось сохранить специализацию."));
  }
  return (await res.json()) as Specialization;
}

export async function deleteSpecialization(id: number): Promise<void> {
  const res = await apiFetch(`${BASE}/${id}`, { method: "DELETE" });
  if (!res || !(res.ok || res.status === 204)) {
    throw new Error(await errorFrom(res, "Не удалось удалить специализацию."));
  }
}

export type SpecializationDraft = {
  name: string;
  role: SpecialistRole | "";
  description: string;
};

export const EMPTY_SPECIALIZATION_DRAFT: SpecializationDraft = {
  name: "",
  role: "",
  description: "",
};

export function draftFromSpecialization(item: Specialization): SpecializationDraft {
  return { name: item.name, role: item.role, description: item.description ?? "" };
}

/**
 * Черновик в тело запроса.
 *
 * `mode` решает судьбу пустого описания, и это не украшение: при создании
 * пустое поле означает «описания нет» и уезжает `null`, при правке — «стереть
 * прежнее», а стирание сервер понимает только пустой строкой (см.
 * `updateSpecialization`).
 */
export function buildSpecializationPayload(
  draft: SpecializationDraft,
  mode: "create" | "update",
): { payload: SpecializationPayload } | { error: string } {
  const name = draft.name.trim();
  if (!name) return { error: "Введите название специализации." };
  if (name.length > SPECIALIZATION_NAME_MAX) {
    return { error: `Название длиннее ${SPECIALIZATION_NAME_MAX} символов сервер не примет.` };
  }
  if (!draft.role) return { error: "Выберите, чья это специализация." };

  const description = draft.description.trim();
  if (description.length > SPECIALIZATION_DESCRIPTION_MAX) {
    return {
      error: `Описание длиннее ${SPECIALIZATION_DESCRIPTION_MAX} символов сервер не примет.`,
    };
  }

  return {
    payload: {
      name,
      role: draft.role,
      description: description || (mode === "update" ? "" : null),
    },
  };
}
