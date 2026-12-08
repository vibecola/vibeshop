/**
 * Поддержка: одно обращение автора с перепиской — для мессенджера на `/support`.
 *
 * Формы ответов — `TicketListItem`, `TicketDetail`, `SupportMessage` и ответы `markRead`,
 * `uploadImage` из `src/lib/support.ts` (они повторяют `api-server/app/routers/support.py`).
 * Переписка живёт в состоянии прогона и создаётся при первом запросе.
 */

const TICKET_ID = 7;
const PHOTO = "https://storage.yandexcloud.net/support-fixture/photo.jpg";

function thread(state) {
  state.support ??= {
    nextId: 103,
    lastRead: 0,
    messages: [
      message(101, "admin", false, "Здравствуйте! Пришлите, пожалуйста, скриншот ошибки.", [], "2026-11-28T09:00:00Z"),
      message(102, "user", true, "Вот, при сохранении товара", [{ url: PHOTO, thumbnail_url: null }], "2026-11-28T09:05:00Z"),
    ],
  };
  return state.support;
}

function message(id, role, mine, body, media, created_at) {
  return {
    id,
    author_role: role,
    author_id: role === "admin" ? 1 : 9,
    body,
    is_mine: mine,
    is_edited: false,
    is_deleted: false,
    created_at,
    media,
  };
}

function detail(state) {
  const data = thread(state);
  return {
    id: TICKET_ID,
    title: "Не сохраняется товар",
    status: "in_progress",
    assigned_to: 1,
    created_at: "2026-11-28T08:59:00Z",
    messages: data.messages,
    unread_count: 0,
    peer_last_read_id: 102,
  };
}

export async function handle({ path, method, url, json, state, readBody }) {
  if (!path.startsWith("/api/support")) return false;
  const data = thread(state);

  if (path === "/api/support/tickets" && method === "GET") {
    if (url.searchParams.get("status") === "closed") return json(200, []);
    const last = data.messages[data.messages.length - 1];
    return json(200, [
      {
        id: TICKET_ID,
        title: "Не сохраняется товар",
        status: "in_progress",
        last_message_at: last.created_at,
        unread_count: 0,
        last_message_preview: last.body,
        last_message_author_role: last.author_role,
      },
    ]);
  }
  if (path === "/api/support/unread-count" && method === "GET") return json(200, { count: 0 });
  if (path === `/api/support/tickets/${TICKET_ID}` && method === "GET") return json(200, detail(state));
  if (path === `/api/support/tickets/${TICKET_ID}/messages` && method === "GET") {
    const since = Number(url.searchParams.get("since") ?? 0);
    return json(200, data.messages.filter((item) => item.id > since));
  }
  if (path === `/api/support/tickets/${TICKET_ID}/messages` && method === "POST") {
    const body = JSON.parse((await readBody()) || "{}");
    const created = message(
      data.nextId++,
      "user",
      true,
      body.body ?? "",
      (body.image_urls ?? []).map((link) => ({ url: link, thumbnail_url: null })),
      new Date().toISOString(),
    );
    data.messages.push(created);
    return json(201, created);
  }
  if (path === `/api/support/tickets/${TICKET_ID}/read` && method === "POST") {
    const body = JSON.parse((await readBody()) || "{}");
    data.lastRead = Math.max(data.lastRead, Number(body.last_message_id) || 0);
    return json(200, { last_read_id: data.lastRead });
  }
  if (path === "/api/support/images" && method === "POST") {
    return json(201, { url: PHOTO, thumbnail_url: null });
  }
  const one = path.match(/^\/api\/support\/messages\/(\d+)$/);
  if (one) {
    const target = data.messages.find((item) => item.id === Number(one[1]) && item.is_mine);
    if (!target) return json(404, { detail: "Сообщение не найдено" });
    if (method === "PATCH") {
      const body = JSON.parse((await readBody()) || "{}");
      target.body = body.body;
      target.is_edited = true;
      return json(200, target);
    }
    if (method === "DELETE") {
      target.is_deleted = true;
      target.body = "";
      return json(200, {});
    }
  }
  return false;
}
