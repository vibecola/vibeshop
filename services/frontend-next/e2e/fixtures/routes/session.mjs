/**
 * Кто пришёл и жива ли его сессия.
 *
 * По этим четырём адресам ходит гейт `src/lib/session.ts` — единственный на
 * весь сайт. Все его исходы решаются здесь, поэтому и держатся они одним
 * файлом: разложив «кто пришёл» по разделам, мы получили бы столько же ответов
 * на один вопрос, сколько разделов.
 */

import { deletedUser, usersByRole } from "../data/identity.mjs";
import { companyFor, specialistFor } from "../state.mjs";

export function handle({ path, method, json, state }) {
  if (path === "/api/users/me") {
    if (state.userStatus !== 200) {
      return json(state.userStatus, { detail: `сценарий: ${state.userStatus}` });
    }
    const user = state.deleted ? deletedUser : usersByRole[state.role];
    return json(200, { ...user, procurement: state.procurement });
  }

  if (path === "/api/companies/me") {
    if (state.companyProfile === "unavailable") return json(503, { detail: "нет связи" });
    const found = companyFor(state);
    // 404, а не пустой объект: `apiGetAuthed` различает их явно, и страница на
    // «нет карточки» обязана отвечать 404, а не «сервис недоступен».
    return found ? json(200, found) : json(404, { detail: "нет карточки" });
  }

  // Админский двойник карточки: тот же объект по явному id. Экраны админки
  // ходят сюда вместо `/companies/me` — своей компании у админа нет.
  if (/^\/api\/companies\/\d+\/admin$/.test(path)) {
    if (state.companyProfile === "unavailable") return json(503, { detail: "нет связи" });
    const found = companyFor(state);
    return found ? json(200, found) : json(404, { detail: "нет карточки" });
  }

  if (path === "/api/specialists/me") {
    if (state.specialistProfile === "unavailable") return json(503, { detail: "нет связи" });
    const found = specialistFor(state);
    return found ? json(200, found) : json(404, { detail: "нет карточки" });
  }

  /**
   * Обновление токена.
   *
   * Куки здесь не трогаем намеренно. Снятие обеих кук на 401 — правило
   * api-server (миграция 162 и разбор в CLAUDE.md), и подделать его тут значило
   * бы сторожить собственную выдумку о сервере. Наша половина договора — что
   * ответ 401 поднимает плашку и НЕ уводит человека со страницы, — проверяется
   * в браузере и от кук не зависит.
   */
  if (path === "/api/auth/refresh" && method === "POST") {
    if (state.refresh === "expired") return json(401, { detail: "сессия закончилась" });
    if (state.refresh === "unavailable") return json(503, { detail: "нет связи" });
    // Проигранная гонка: отказ ровно один. Считаем по общему счётчику походов,
    // чтобы не заводить рядом с ним второй такой же.
    if (state.refresh === "expired-once") {
      const seen = state.calls.get("POST /api/auth/refresh") ?? 0;
      if (seen <= 1) return json(401, { detail: "Недействительный refresh-токен" });
    }
    return json(200, { ok: true });
  }

  /**
   * Выход.
   *
   * Сессию после него надо и правда гасить: страница входа уводит обратно
   * любого, кому `/api/users/me` ответил 200, и заглушка, отвечающая 200 после
   * выхода, сторожила бы круг вместо выхода из него.
   */
  if (path === "/api/auth/logout" && method === "POST") {
    state.userStatus = 401;
    return json(200, { ok: true });
  }

  /*
   * Запомненные аккаунты браузера (NEC-584). Форма — `AccountListResponse` из
   * `api-server/app/routers/account_slots.py`: всегда 200, у гостя пустой
   * список. Соседних входов в прогоне нет, поэтому в списке только текущий.
   */
  if (path === "/api/auth/accounts" && method === "GET") {
    if (state.userStatus !== 200) return json(200, { accounts: [] });
    const user = state.deleted ? deletedUser : usersByRole[state.role];
    return json(200, {
      accounts: [
        {
          user_id: user.id,
          username: user.username ?? "e2e",
          user_type: user.user_type,
          name: user.username ?? "e2e",
          avatar: null,
          current: true,
          expired: false,
        },
      ],
    });
  }

  // Бейдж непрочитанного стоит в каркасе, то есть на КАЖДОМ экране кабинета и
  // админки. Без этого ответа любой спек тащит за собой 404 в консоли, и
  // настоящую поломку в этом шуме не видно.
  if (path.endsWith("/support/unread-count")) return json(200, { count: 0 });

  return false;
}
