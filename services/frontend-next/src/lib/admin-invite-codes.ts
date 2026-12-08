/**
 * Инвайт-коды — типы, ручки и подписи.
 *
 * Источник: `app/routers/admin.py` (секция «Invite Codes»),
 * `app/models/invite_codes.py`, `app/services/invite_codes.py` в api-server.
 *
 *  * `GET /api/admin/invite-codes` — все коды, сгруппированные по названию
 *    компании. Ключ — само название, коды без компании лежат под ключом
 *    `unassigned`. В описании ручки обещан ключ «без компании», но
 *    `list_invite_codes_grouped` кладёт именно `unassigned`; верно последнее.
 *  * `POST /api/admin/invite-codes` — создание пачкой, ответ 201 со списком
 *    созданных кодов вместе с `invite_url`;
 *  * `DELETE /api/admin/invite-codes/{id}` — удаление.
 *
 * Тип и роль — два разных поля, и путать их нельзя. `target_type` отвечает,
 * кем станет человек: `specialist` или `company`. `role` есть только у
 * специалиста и равна `expert` либо `master`; для компании сервер её
 * запрещает (валидатор `InviteCodeCreate.validate_role_for_target`). Поэтому
 * на экране один выбор из трёх, а в запрос он разворачивается в пару полей.
 */

import { apiFetch, errorFrom } from "./auth-client";

const ENDPOINT = "/api/admin/invite-codes";

/** Ключ группы «коды без компании» в ответе сервера. */
export const UNASSIGNED = "unassigned";

/** Потолок пачки — тот же, что у `InviteCodeCreate.count`. */
export const MAX_COUNT = 100;

export type InviteCode = {
  id: number;
  invite_code: string;
  /** Готовая ссылка `/login?invite_code=...`, её собирает сервер из `SITE_URL`. */
  invite_url: string;
  target_type: string;
  role: string | null;
  company_name: string | null;
  is_used: boolean;
  created_at: string;
  used_at: string | null;
};

/** Ключ — название компании либо `unassigned`. */
export type InviteCodeGroups = Record<string, InviteCode[]>;

/** Что выбирают на экране: три взаимоисключающих варианта. */
export type InviteKind = "master" | "expert" | "company";

export const INVITE_KINDS: ReadonlyArray<{
  kind: InviteKind;
  label: string;
  icon: string;
  /** Цвета плитки выбора и таблетки в списке — одни и те же. */
  accent: string;
  chip: string;
}> = [
  {
    kind: "master",
    label: "Мастер",
    icon: "engineering",
    accent: "border-amber-300 bg-amber-50 text-amber-600",
    chip: "bg-amber-100 text-amber-700",
  },
  {
    kind: "expert",
    label: "Эксперт",
    icon: "palette",
    accent: "border-violet-300 bg-violet-50 text-violet-600",
    chip: "bg-violet-100 text-violet-700",
  },
  {
    kind: "company",
    label: "Компания",
    icon: "business",
    accent: "border-teal-300 bg-teal-50 text-teal-600",
    chip: "bg-teal-100 text-teal-700",
  },
];

/**
 * Подпись и цвет таблетки кода.
 *
 * Смотрим сначала на роль, потом на тип: у специалиста тип всегда один и тот
 * же, а различает коды именно роль. Незнакомое значение печатается как есть —
 * это честнее, чем показать чужую подпись.
 */
export function kindOf(code: InviteCode): { label: string; chip: string } {
  const byRole = INVITE_KINDS.find((item) => item.kind === code.role);
  if (byRole) return { label: byRole.label, chip: byRole.chip };
  if (code.target_type === "company") {
    const company = INVITE_KINDS[2];
    return { label: company.label, chip: company.chip };
  }
  return {
    label: code.role || code.target_type || "—",
    chip: "bg-gray-100 text-gray-600",
  };
}

/** Название группы для заголовка карточки. */
export function groupLabel(key: string): string {
  return key === UNASSIGNED ? "Без компании" : key;
}

export function isEmpty(groups: InviteCodeGroups): boolean {
  return Object.values(groups).every((codes) => !Array.isArray(codes) || codes.length === 0);
}

export async function fetchInviteCodes(): Promise<InviteCodeGroups> {
  const response = await apiFetch(ENDPOINT);
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось загрузить инвайт-коды."));
  }
  const data = (await response.json().catch(() => null)) as InviteCodeGroups | null;
  if (!data || typeof data !== "object") return {};
  // Пустые группы отсеиваем здесь: пустой `unassigned` приходит всегда, и
  // карточка «Без компании: 0 кодов» была бы про ничего.
  return Object.fromEntries(
    Object.entries(data).filter(([, codes]) => Array.isArray(codes) && codes.length > 0),
  );
}

export type CreateParams = {
  kind: InviteKind;
  companyName: string;
  count: number;
};

export async function createInviteCodes({
  kind,
  companyName,
  count,
}: CreateParams): Promise<InviteCode[]> {
  const body: Record<string, unknown> = { count };
  if (kind === "company") {
    body.target_type = "company";
  } else {
    body.target_type = "specialist";
    body.role = kind;
  }
  const name = companyName.trim();
  if (name) body.company_name = name;

  const response = await apiFetch(ENDPOINT, { method: "POST", body });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось создать коды."));
  }
  const data = await response.json().catch(() => null);
  return Array.isArray(data) ? (data as InviteCode[]) : [];
}

export async function deleteInviteCode(id: number): Promise<void> {
  const response = await apiFetch(`${ENDPOINT}/${id}`, { method: "DELETE" });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось удалить код."));
  }
}
