const BASE = "/api/procurement/company";
const CREATED = "2026-11-24T09:00:00Z";
const DESIGNER_PHONE = "+7 900 815-48-39";
const REQUESTS = [
  {
    id: 12,
    text: "Люстра на четыре лампы из матовой латуни для обеденной зоны",
    category_id: 1,
    category_name: "Люстры",
    city_name: "Казань",
    deadline: "2026-12-19",
    budget_kopecks: 6_000_000,
  },
  {
    id: 13,
    text: "Два настенных светильника с молочным стеклом для спальни",
    category_id: 3,
    category_name: "Бра",
    city_name: "Казань",
    deadline: "2027-01-22",
    budget_kopecks: 4_000_000,
  },
  {
    id: 14,
    text: "Подвесной светильник с длинным текстильным кабелем для кухни",
    category_id: 1,
    category_name: "Люстры",
    city_name: "Самара",
    deadline: null,
    budget_kopecks: null,
  },
];

const CONTACT = { id: 5, name: "Ольга Котова", phone: "+7 900 555-24-17" };
const CATALOG_PRODUCT = {
  id: 81,
  name: "Подвесная люстра Lume Brass",
  sku: "LB-81",
  price: 41_900,
  in_stock: true,
  quantity: 5,
};

const offers = new WeakMap();
const companyMessages = new WeakMap();
function offersFor(state) {
  if (!offers.has(state)) offers.set(state, new Map());
  return offers.get(state);
}
function messagesFor(state) {
  if (!companyMessages.has(state)) {
    const map = new Map();
    map.set(12, [
      {
        id: 1,
        request_id: 12,
        company_id: 5,
        sender_role: "designer",
        text: "Добрый день! Подскажите, есть ли в наличии в матовой латуни и уложимся ли по доставке до 19 декабря?",
        quote_text: null,
        quote_sender: null,
        read_at: null,
        created_at: "2026-11-24T10:15:00Z",
      },
    ]);
    companyMessages.set(state, map);
  }
  return companyMessages.get(state);
}

const svg = (fill) =>
  `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300"><rect width="400" height="300" fill="${fill}"/></svg>`)}`;
const DESIGNER_FILES = [
  { id: 1, url: svg("#d6c7b5"), thumbnail_url: svg("#d6c7b5"), kind: "image", original_name: "Гостиная.jpg", size_bytes: 120000, sort_order: 0, status: "ready" },
  { id: 2, url: svg("#68756a"), thumbnail_url: svg("#68756a"), kind: "image", original_name: "Референс дивана.jpg", size_bytes: 98000, sort_order: 1, status: "ready" },
  { id: 3, url: "/procurement-fixture-plan.pdf", thumbnail_url: null, kind: "pdf", original_name: "План.pdf", size_bytes: 22000, sort_order: 2, status: "ready" },
];

function listItem(request, offer) {
  return {
    ...request,
    title: request.text,
    status: "open",
    created_at: CREATED,
    closed_at: null,
    my_offer_status: offer?.status ?? null,
    files_count: 0,
    outcome: offer?.status === "accepted" ? "won" : null,
    is_unread: !offer,
    // Почему заявка у компании: «Бра» пришли по направлению из описания, люстры — по каталогу.
    match: request.category_id === 3
      ? { kind: "direction", catalog_products: null, direction: "Освещение" }
      : { kind: "catalog", catalog_products: 5, direction: null },
  };
}

function offerItem(item) {
  const catalog = item.product_id === CATALOG_PRODUCT.id;
  const price = catalog ? CATALOG_PRODUCT.price * 100 : item.price_kopecks;
  return {
    ...item,
    kind: catalog ? "product" : "custom",
    product_id: catalog ? CATALOG_PRODUCT.id : null,
    name: catalog ? CATALOG_PRODUCT.name : item.name,
    description: item.description ?? null,
    image_url: null,
    files: item.files ?? [],
    price_kopecks: price,
    price_from: item.price_from ?? false,
    final_price_kopecks: price,
    catalog_price_kopecks: catalog ? price : null,
    is_live: true,
  };
}

export async function handle({ path, method, state, url, json, readBody }) {
  if (!state.procurement || state.role !== "company") return;
  const companyOffers = offersFor(state);
  const store = messagesFor(state);
  const unread = (id) => (store.get(id) ?? []).filter((message) => message.sender_role === "designer" && !message.read_at);
  const markRead = (id, through = Infinity) => {
    for (const message of unread(id)) {
      if (message.id <= through) message.read_at = new Date().toISOString();
    }
  };
  if (method === "POST" && path === `${BASE}/requests/read-all`) {
    for (const request of REQUESTS) markRead(request.id);
    return json(204);
  }
  const readMatch = path.match(/\/requests\/(\d+)\/messages\/read$/);
  if (method === "POST" && readMatch) {
    markRead(Number(readMatch[1]), Number(url.searchParams.get("through_id")));
    return json(204);
  }
  if (method === "GET" && [`${BASE}/requests`, `${BASE}/requests/categories`].includes(path)) {
    const tab = url.searchParams.get("tab") ?? "new";
    const query = (url.searchParams.get("q") ?? "").toLocaleLowerCase("ru");
    const items = REQUESTS
      .map((request) => ({
        ...listItem(request, companyOffers.get(request.id)),
        designer_name: "Анна Орлова",
        unread_messages_count: unread(request.id).length,
        last_message_preview: unread(request.id).at(-1)?.text ?? null,
      }))
      .filter((request) => (tab === "new" && request.my_offer_status === null)
        || (tab === "mine" && request.my_offer_status !== null && request.my_offer_status !== "accepted")
        || (tab === "won" && request.my_offer_status === "accepted"))
      .filter((request) => `${request.text} ${request.category_name} ${request.designer_name}`.toLocaleLowerCase("ru").includes(query));
    if (path.endsWith("/categories")) {
      return json(200, [...new Map(items.map((item) => [item.category_id, { id: item.category_id, name: item.category_name }])).values()]);
    }
    const category = Number(url.searchParams.get("category_id"));
    const visible = category ? items.filter((item) => item.category_id === category) : items;
    const offset = Number(url.searchParams.get("offset") ?? 0);
    const limit = Number(url.searchParams.get("limit") ?? 20);
    return json(200, { items: visible.slice(offset, offset + limit), total: visible.length, offset, limit });
  }
  if (method === "GET" && path === `${BASE}/requests/tab-counts`) {
    const unreadRequests = REQUESTS.filter((request) => unread(request.id).length > 0);
    return json(200, {
      new: REQUESTS.length - companyOffers.size,
      mine: [...companyOffers.values()].filter((offer) => offer.status !== "accepted").length,
      won: [...companyOffers.values()].filter((offer) => offer.status === "accepted").length,
      closed: 0,
      unread_chats: {
        new: unreadRequests.filter((request) => !companyOffers.has(request.id)).length,
        mine: unreadRequests.filter((request) => companyOffers.get(request.id)?.status === "sent").length,
        won: unreadRequests.filter((request) => companyOffers.get(request.id)?.status === "accepted").length,
        closed: 0,
      },
      unread_chat_count: unreadRequests.length,
    });
  }
  if (method === "GET" && path === `${BASE}/requests/new-count`) {
    return json(200, { count: REQUESTS.filter((request) => unread(request.id).length > 0).length });
  }
  if (method === "GET" && path === `${BASE}/contacts`) return json(200, [CONTACT]);
  if (method === "GET" && path === "/api/search/key/company") {
    return json(200, {
      key: "company-procurement",
      node_url: url.origin,
      expires_at: Date.now() / 1000 + 3600,
    });
  }
  if (method === "GET" && path === "/collections/products/documents/search") {
    return json(200, { found: 1, hits: [{ document: CATALOG_PRODUCT }] });
  }
  if (path === "/__procurement/company/choice" && method === "POST") {
    const { requestId, selected } = JSON.parse(await readBody());
    const offer = companyOffers.get(requestId);
    if (!offer) return json(404, { detail: "Предложение не найдено" });
    offer.status = selected ? "accepted" : "sent";
    return json(200, { ok: true });
  }
  // Длинная ветка для проверки страниц: `count` реплик дизайнера перед уже имеющимися.
  if (path === "/__procurement/company/long-thread" && method === "POST") {
    const { requestId, count } = JSON.parse(await readBody());
    const store = messagesFor(state);
    const list = store.get(requestId) ?? [];
    const start = Date.parse("2026-11-01T09:00:00Z");
    const seeded = Array.from({ length: count }, (_, i) => ({
      id: 1000 + i,
      request_id: requestId,
      company_id: 5,
      sender_role: i % 2 ? "company" : "designer",
      text: `Реплика №${i + 1}`,
      quote_text: null,
      quote_sender: null,
      read_at: new Date(start).toISOString(),
      created_at: new Date(start + i * 60_000).toISOString(),
    }));
    // Номера — по порядку: старые реплики меньше уже имеющихся.
    const rest = list.map((m, i) => ({ ...m, id: 1000 + count + i }));
    store.set(requestId, [...seeded, ...rest]);
    return json(200, { ok: true });
  }
  const editMatch = path.match(/^\/api\/procurement\/company\/requests\/(\d+)\/messages\/(\d+)$/);
  if (method === "PATCH" && editMatch) {
    const list = messagesFor(state).get(Number(editMatch[1])) ?? [];
    const msg = list.find((m) => m.id === Number(editMatch[2]) && m.sender_role === "company");
    if (!msg) return json(404, { detail: "Сообщение не найдено" });
    const { text } = JSON.parse(await readBody());
    if (text.trim() !== msg.text) Object.assign(msg, { text: text.trim(), edited_at: new Date().toISOString() });
    return json(200, msg);
  }
  const msgMatch = path.match(/^\/api\/procurement\/company\/requests\/(\d+)\/messages$/);
  if (msgMatch) {
    const reqId = Number(msgMatch[1]);
    const request = REQUESTS.find((entry) => entry.id === reqId);
    if (!request) return json(404, { detail: "Заявка не найдена" });
    const store = messagesFor(state);
    const list = store.get(reqId) ?? [];
    if (method === "GET") {
      const unreadCount = unread(reqId).length;
      // Страницами, как api-server: последние `limit`, старше `before_id` — листанием вверх.
      const before = Number(url.searchParams.get("before_id") ?? 0);
      const limit = Number(url.searchParams.get("limit") ?? 50);
      const older = before ? list.filter((m) => m.id < before) : list;
      const page = older.slice(-limit).map((message) => ({ ...message }));
      if (!before && url.searchParams.get("mark_read") !== "false") markRead(reqId);
      return json(200, {
        request_id: reqId,
        company_id: 5,
        messages: page,
        unread_count: unreadCount,
        has_more: older.length > page.length,
        total: list.length,
      });
    }
    if (method === "POST") {
      const payload = JSON.parse(await readBody());
      const msg = {
        id: Date.now(),
        request_id: reqId,
        company_id: 5,
        sender_role: "company",
        text: payload.text,
        quote_text: payload.quote_text ?? null,
        quote_sender: payload.quote_sender ?? null,
        read_at: null,
        created_at: new Date().toISOString(),
      };
      list.push(msg);
      store.set(reqId, list);
      return json(201, msg);
    }
  }
  const match = path.match(/^\/api\/procurement\/company\/requests\/(\d+)(\/offer)?$/);
  if (!match) return;
  const request = REQUESTS.find((entry) => entry.id === Number(match[1]));
  if (!request) return json(404, { detail: "Заявка не найдена" });
  const offer = companyOffers.get(request.id);
  if (match[2] && method === "PUT") {
    const body = JSON.parse(await readBody());
    const next = {
      ...body,
      id: 200 + request.id,
      status: offer?.status ?? "sent",
      items: body.items.map(offerItem),
      delivery_terms: null,
      service_terms: null,
      comment: null,
      created_at: CREATED,
      updated_at: new Date().toISOString(),
    };
    companyOffers.set(request.id, next);
    return json(200, next);
  }
  if (match[2] && method === "DELETE") {
    companyOffers.delete(request.id);
    return json(204);
  }
  if (!match[2] && method === "GET") {
    return json(200, {
      ...listItem(request, offer),
      specialist: { id: 23, full_name: "Анна Орлова", avatar_url: null },
      contact: {
        mode: "designer",
        name: "Анна Орлова",
        phone: offer?.status === "accepted" ? DESIGNER_PHONE : null,
        specialist_id: 23,
      },
      // Файлы дизайнера: два фото (открываются просмотром) и PDF (ссылкой). Картинки — data:,
      // чтобы набору не нужен был ни сервер файлов, ни маршрут.
      files: DESIGNER_FILES,
      my_offer: offer ?? null,
      reward_allowed: false,
    });
  }
}
