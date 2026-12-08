import { cache } from "react";
import { cookies } from "next/headers";
import { INTERNAL_API_BASE_URL } from "./env";

/**
 * Серверный клиент api-server.
 *
 * Это НЕ то же, что `src/lib/auth-client.ts`: тот живёт в браузере, куку
 * прикладывает сам браузер, и на 401 он обновляет токен. Здесь ни window, ни
 * редиректов нет — решение, что делать с отказом, принимает вызывающая
 * страница.
 *
 * Куку сессии приходится прикладывать руками: fetch на сервере ничего о
 * браузере не знает. Ходим при этом по внутреннему адресу api-server, мимо
 * nginx — тот же приём, что у _fetch_user в services/frontend/main.py.
 */

export type AuthStatus =
  | "authenticated"
  | "unauthorized"
  | "not_found"
  | "unavailable";

export type AuthedResult<T> =
  | { status: "authenticated"; data: T }
  | { status: "unauthorized"; data: null }
  | { status: "not_found"; data: null }
  | { status: "unavailable"; data: null };

/**
 * GET к api-server от имени текущего посетителя.
 *
 * Статусы вместо исключения намеренно, и различать их обязательно:
 * `unauthorized` — гнать на логин; `not_found` — объекта нет или он не наш, и
 * страница обязана отдать 404, а не «сервис недоступен»; `unavailable` —
 * api-server лежит, и это не повод разлогинивать человека.
 *
 * Обёрнуто в `cache` из React: в пределах одного рендера страница и её
 * компоненты спрашивают `/api/users/me` и `/api/companies/me` не по разу, и
 * без дедупликации каждый такой вопрос стоил бы отдельного похода в api-server.
 * Кэш живёт ровно один запрос — между посетителями ничего не переиспользуется.
 */
export const apiGetAuthed = cache(async function apiGetAuthed<T>(
  path: string,
): Promise<AuthedResult<T>> {
  const accessToken = (await cookies()).get("access_token")?.value;
  if (!accessToken) return { status: "unauthorized", data: null };

  let response: Response;
  try {
    response = await fetch(`${INTERNAL_API_BASE_URL}${path}`, {
      headers: {
        Accept: "application/json",
        Cookie: `access_token=${accessToken}`,
      },
      // Ответы персональные — кэшировать их между посетителями нельзя.
      cache: "no-store",
    });
  } catch {
    return { status: "unavailable", data: null };
  }

  if (response.status === 401 || response.status === 403) {
    return { status: "unauthorized", data: null };
  }
  // 404 отделён от прочих отказов: «такого товара у вас нет» и «отчёты лежат»
  // — разные экраны, и слив их в один, страница показывала бы кнопку
  // «повторить» там, где повторять нечего.
  if (response.status === 404) return { status: "not_found", data: null };
  if (!response.ok) return { status: "unavailable", data: null };

  try {
    return { status: "authenticated", data: (await response.json()) as T };
  } catch {
    return { status: "unavailable", data: null };
  }
});
