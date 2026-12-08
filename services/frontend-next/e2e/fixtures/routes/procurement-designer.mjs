const CREATED = "2026-11-22T09:00:00Z";
const PHOTO = "/procurement-fixture-photo.svg";
const PLAN = "/procurement-fixture-plan.pdf";
const TITLE = "Квартира на Петровском острове";
const SOFAS = "Два дивана в светлой ткани для гостиной";
const LAMP = "Красный торшер с направленным светом";
const LONG = "Низкий модульный диван с широкими подлокотниками и сменными чехлами из плотной ткани тёплого серо-бежевого оттенка. Нужна угловая конфигурация с оттоманкой справа, высота спинки до 85 см, глубина посадки от 60 см. Доставка с подъёмом и сборкой в Санкт-Петербурге.";

const categories = [
  { id: 31, name: "Диваны", path: "Мебель / Гостиная / Диваны", companies_count: 19 },
  { id: 32, name: "Напольные светильники", path: "Освещение / Напольные светильники", companies_count: 8 },
];

const materials = [
  { id: 1, url: PHOTO, thumbnail_url: PHOTO, kind: "image", original_name: "Референс гостиной.svg", size_bytes: 11000, sort_order: 0, status: "ready" },
  { id: 2, url: PLAN, thumbnail_url: null, kind: "pdf", original_name: "План расстановки.pdf", size_bytes: 22000, sort_order: 1, status: "ready" },
];

function parsed(text, categoryId) {
  const category = categories.find((row) => row.id === categoryId);
  return {
    text,
    category_id: category?.id ?? null,
    category_name: category?.name ?? null,
    companies_count: category?.companies_count ?? null,
  };
}

function request(id, text, categoryId, offers = []) {
  return {
    ...parsed(text, categoryId),
    id, category_source: "ai", status: "open", is_closed: false,
    is_replaced: false, sort_order: id - 1, offers, offers_count: offers.length,
    opened_count: 2, created_at: CREATED, updated_at: CREATED,
    budget_kopecks: null, deadline: null,
  };
}

function offer(id, company, product, image, price) {
  return {
    id,
    company: { id, name: company, slug: null, logo_url: null },
    status: "sent",
    items: [{
      kind: "product", product_id: id + 100, name: product, description: null,
      image_url: image, files: [], price_kopecks: price, price_from: false,
      discount_kind: null, discount_value: null, final_price_kopecks: price,
      is_live: true, catalog_price_kopecks: null, previous: null,
    }],
    delivery_terms: null, service_terms: null, comment: null,
    terms: "Образцы ткани покажем в шоуруме. Сборка включена.",
    delivery_date: "2026-12-09",
    manager_name: "Мария", manager_phone: "+7 999 258-14-16",
    reward_kind: null, reward_value: null, created_at: CREATED, updated_at: CREATED,
    is_new: true, is_changed: false, changes_count: 0, is_outdated: false,
    accepted_at: null, accepted_snapshot: null, changed_after_accept: false,
  };
}

function project(id, title, requests, status = "active", files = materials) {
  return {
    id, title, requests, status, files, city_id: 1, city_name: "Санкт-Петербург",
    budget_kopecks: null, deadline: "2026-12-15", created_at: CREATED, updated_at: CREATED,
    cover_url: files.find((file) => file.kind === "image")?.thumbnail_url ?? null,
    client_note: "Проверить оттенок ткани при дневном свете.",
    contact_mode: "designer", client_name: null, client_phone: null,
    contact: { mode: "designer", name: "Анна", phone: "+7 999 123-45-67", specialist_id: 23 },
  };
}

function measured(entry) {
  const offers = entry.requests.flatMap((row) => row.offers);
  return {
    ...entry,
    requests: entry.requests.map((row) => ({
      ...row,
      offers_count: row.offers.filter((offer) => offer.status !== "rejected").length,
    })),
    requests_count: entry.requests.length,
    open_requests_count: entry.requests.filter((row) => !row.is_closed).length,
    request_previews: entry.requests.slice(0, 3).map((row) => row.text),
    request_summaries: entry.requests.slice(0, 3).map((row) => ({
      text: row.text,
      offers_count: row.offers.filter((offer) => offer.status !== "rejected").length,
      selected: row.offers.some((offer) => offer.status === "accepted"),
    })),
    requests_with_offers_count: entry.requests.filter((row) => row.offers.some((offer) => offer.status !== "rejected")).length,
    offers_count: offers.length,
    new_offers_count: offers.filter((row) => row.is_new && row.status === "sent").length,
    selected_count: offers.filter((row) => row.status === "accepted").length,
    companies_count: entry.status === "active" ? 24 : 0,
    opened_count: 6,
    responded_count: new Set(offers.map((row) => row.company.id)).size,
  };
}

const datasets = new WeakMap();
const threadsMap = new WeakMap();

function threadsFor(state) {
  if (threadsMap.has(state)) return threadsMap.get(state);
  const store = new Map();
  store.set("11:51", {
    company_id: 51,
    company_name: "Северная мебельная мастерская",
    company_logo_url: null,
    messages: [
      {
        id: 1,
        request_id: 11,
        company_id: 51,
        sender_role: "company",
        text: "Здравствуйте! Подскажите, нужна ли раскладная секция или только стационарная посадка? Можем прислать фото 3 оттенков рогожки.",
        quote_text: null,
        quote_sender: null,
        read_at: CREATED,
        created_at: "2026-11-25T18:24:00Z",
      },
      {
        id: 2,
        request_id: 11,
        company_id: 51,
        sender_role: "designer",
        text: "Стационарная посадка, глубина до 100 см. Тёплый серый или бежевый оттенок.",
        quote_text: "Подскажите, нужна ли раскладная секция или только стационарная посадка?",
        quote_sender: "Северная мебельная мастерская",
        read_at: CREATED,
        created_at: "2026-11-25T18:40:00Z",
      },
      {
        id: 3,
        request_id: 11,
        company_id: 51,
        sender_role: "company",
        text: "Отлично, приложили предложение со скидкой и образцами ткани в шоуруме.",
        quote_text: null,
        quote_sender: null,
        read_at: null,
        created_at: "2026-11-26T10:13:00Z",
      },
    ],
  });
  store.set("11:95", {
    company_id: 95,
    company_name: "Ателье Диванов",
    company_logo_url: null,
    messages: [
      {
        id: 4,
        request_id: 11,
        company_id: 95,
        sender_role: "company",
        text: "Подскажите, рассматриваете ли съёмные чехлы из букле? От этого зависит расчёт стоимости.",
        quote_text: null,
        quote_sender: null,
        read_at: null,
        created_at: "2026-11-26T11:05:00Z",
      },
    ],
  });
  threadsMap.set(state, store);
  return store;
}

function dataset(state) {
  if (datasets.has(state)) return datasets.get(state);
  const multiple = [
    offer(51, "Северная мебельная мастерская", "Диван Sova в фактурной ткани с глубоким сиденьем и широкими подлокотниками", PHOTO, 124_500_00),
    offer(52, "Forma", "Диван Mellow", null, 98_000_00),
    offer(53, "Дом и ткань", "Модульный диван Loft", PHOTO, 112_000_00),
  ];
  const entries = state.name === "procurement-empty" ? [] : [
    project(41, TITLE, [request(11, SOFAS, 31, multiple), request(12, LAMP, 32)]),
    project(42, "Гостиная на Литейном", [request(13, SOFAS, 31, multiple.slice(0, 1).map((row) => ({ ...row, id: 54 })))], "active", []),
    project(43, "Освещение в мастерской", [request(14, LAMP, 32)], "active", []),
    project(44, "Апартаменты для сдачи", [request(15, SOFAS, 31)], "archived", []),
  ];
  datasets.set(state, entries);
  return entries;
}

export async function handle({ path, method, url, state, json, readBody }) {
  if (!state.procurement || state.role !== "specialist") return;
  if (method === "GET" && (path === "/api/cities/" || path === "/api/cities")) {
    return json(200, {
      cities: [
        { id: 1, name: "Санкт-Петербург" },
        { id: 2, name: "Москва" },
        { id: 3, name: "Казань" },
      ],
    });
  }
  if (!path.startsWith("/api/procurement/")) return;
  const entries = dataset(state);
  const body = async () => JSON.parse(await readBody());
  if (path === "/api/procurement/new-count") return json(200, { count: 0 });
  if (path === "/api/procurement/categories") return json(200, categories);

  if (method === "POST" && path === "/api/procurement/parse") {
    const { text } = await body();
    let rows = [parsed(SOFAS, 31), parsed(LAMP, null)];
    if (text.includes("Два дивана шириной")) rows = [parsed(SOFAS, 31)];
    if (text.includes("длинный список")) rows = [parsed(LONG, 31), ...Array.from({ length: 10 }, (_, index) => parsed(`Торшер для комнаты ${index + 2}`, 32))];
    if (text === SOFAS) rows = [parsed("Угловой диван", 31), parsed("Отдельный прямой диван", 31)];
    return json(200, { title: TITLE, requests: rows, recognized: true });
  }
  if (method === "POST" && path === "/api/procurement/review") {
    const { requests } = await body();
    return json(200, { requests: requests.map((row) => parsed(row.text, row.category_id)), recognized: true });
  }
  if (method === "POST" && path === "/api/procurement/files/images") {
    return json(201, { ...materials[0], original_name: "Референс.jpg" });
  }
  if (method === "POST" && path === "/api/procurement/files/pdf") {
    return json(201, { url: "/procurement-fixture-upload", fields: {}, file_url: PLAN });
  }
  if (path === "/api/procurement/projects") {
    if (method === "GET") {
      const status = url.searchParams.get("status");
      const q = url.searchParams.get("q")?.toLowerCase();
      const items = entries.filter((entry) => (!status || entry.status === status) && (!q || entry.title.toLowerCase().includes(q)));
      const threads = [...threadsFor(state).entries()];
      // Непрочитанные сообщения компаний по заявкам проекта — как `unread_messages_count` у api-server.
      const unread = (entry) => {
        const ids = new Set(entry.requests.map((row) => row.id));
        return threads
          .filter(([key]) => ids.has(Number(key.split(":")[0])))
          .reduce((sum, [, thread]) => sum + thread.messages.filter((m) => m.sender_role === "company" && !m.read_at).length, 0);
      };
      const rows = items.map((entry) => ({ ...measured(entry), unread_messages_count: unread(entry) }));
      return json(200, { items: rows, total: items.length, offset: 0, limit: 20 });
    }
    if (method === "POST") {
      const create = await body();
      const files = create.files.map((file, index) => ({ ...file, id: index + 1, status: "ready", sort_order: index, size_bytes: 100 }));
      const entry = project(61, create.title ?? TITLE, create.requests.map((row, index) => request(index + 70, row.text, row.category_id)), "active", files);
      entry.contact.phone = create.designer_phone ?? entry.contact.phone;
      entries.push(entry);
      return json(201, measured(entry));
    }
  }
  const projectRoute = path.match(/^\/api\/procurement\/projects\/(\d+)(?:\/(close|reopen|requests))?$/);
  if (projectRoute) {
    const entry = entries.find((row) => row.id === Number(projectRoute[1]));
    if (!entry) return json(404, { detail: "Проект не найден" });
    if (method === "GET") return json(200, measured(entry));
    if (method === "DELETE") {
      entries.splice(entries.indexOf(entry), 1);
      return json(200, {});
    }
    if (method === "PATCH") Object.assign(entry, await body());
    if (projectRoute[2] === "close") entry.status = "archived";
    if (projectRoute[2] === "reopen") entry.status = "active";
    if (projectRoute[2] === "requests") {
      const { requests } = await body();
      entry.requests.push(...requests.map((row, index) => request(200 + index, row.text, row.category_id)));
    }
    return json(200, measured(entry));
  }
  const requestRoute = path.match(/^\/api\/procurement\/requests\/(\d+)(\/split)?$/);
  if (requestRoute) {
    const id = Number(requestRoute[1]);
    const entry = entries.find((row) => row.requests.some((candidate) => candidate.id === id));
    if (!entry) return json(404, { detail: "Заявка не найдена" });
    const row = entry.requests.find((candidate) => candidate.id === id);
    if (method === "DELETE") entry.requests.splice(entry.requests.indexOf(row), 1);
    if (method === "PATCH") {
      const change = await body();
      if (change.closed !== undefined) {
        row.status = change.closed ? "closed" : "open";
        row.is_closed = change.closed;
      }
      Object.assign(row, parsed(change.text ?? row.text, change.category_id ?? row.category_id));
    }
    if (requestRoute[2] === "/split") {
      const { requests } = await body();
      row.is_closed = true;
      row.status = "closed";
      row.is_replaced = true;
      entry.requests.push(...requests.map((part, index) => request(100 + index, part.text, part.category_id)));
    }
    return json(200, measured(entry));
  }
  const action = path.match(/^\/api\/procurement\/offers\/(\d+)\/(accept|unaccept|reject|unreject)$/);
  if (method === "POST" && action) {
    for (const entry of entries) {
      const row = entry.requests.flatMap((item) => item.offers).find((item) => item.id === Number(action[1]));
      if (row) {
        row.status = { accept: "accepted", unaccept: "sent", reject: "rejected", unreject: "sent" }[action[2]];
        row.is_new = false;
        return json(200, measured(entry));
      }
    }
  }
  const historyMatch = path.match(/^\/api\/procurement\/offers\/(\d+)\/history$/);
  if (method === "GET" && historyMatch) {
    const offerId = Number(historyMatch[1]);
    return json(200, {
      offer_id: offerId,
      revisions: [
        {
          id: 1,
          kind: "sent",
          created_at: CREATED,
          items: [],
          reward_kind: null,
          reward_value: null,
          delivery_terms: null,
          service_terms: null,
          changes: [],
        },
      ],
    });
  }
  // Старый адрес заявки из писем, пушей и уведомлений кабинета ведёт в её проект.
  const requestProject = path.match(/^\/api\/procurement\/requests\/(\d+)\/project$/);
  if (method === "GET" && requestProject) {
    const owner = entries.find((entry) => entry.requests.some((row) => row.id === Number(requestProject[1])));
    return owner ? json(200, { project_id: owner.id }) : json(404, { detail: "Заявка не найдена" });
  }
  const threadsRoute = path.match(/^\/api\/procurement\/projects\/(\d+)\/threads$/);
  if (method === "GET" && threadsRoute) {
    const entry = entries.find((row) => row.id === Number(threadsRoute[1]));
    if (!entry) return json(404, { detail: "Проект не найден" });
    const reqIds = new Set(entry.requests.map((r) => r.id));
    const store = threadsFor(state);
    const summaries = [];
    for (const [key, thread] of store.entries()) {
      const [reqIdStr] = key.split(":");
      const reqId = Number(reqIdStr);
      if (!reqIds.has(reqId) || thread.messages.length === 0) continue;
      const last = thread.messages[thread.messages.length - 1];
      summaries.push({
        request_id: reqId,
        company_id: thread.company_id,
        company_name: thread.company_name,
        company_logo_url: thread.company_logo_url,
        messages_count: thread.messages.length,
        unread_count: thread.messages.filter((m) => m.sender_role === "company" && !m.read_at).length,
        last_message_text: last.text,
        last_sender_role: last.sender_role,
        last_message_at: last.created_at,
      });
    }
    return json(200, summaries);
  }
  // Правка своего сообщения: как у api-server, чужое или из другой ветки — 404, текст и `edited_at`.
  const editRoute = path.match(/^\/api\/procurement\/requests\/(\d+)\/messages\/(\d+)\/(\d+)$/);
  if (method === "PATCH" && editRoute) {
    const thread = threadsFor(state).get(`${editRoute[1]}:${editRoute[2]}`);
    const msg = thread?.messages.find((m) => m.id === Number(editRoute[3]) && m.sender_role === "designer");
    if (!msg) return json(404, { detail: "Сообщение не найдено" });
    const { text } = await body();
    if (text.trim() !== msg.text) Object.assign(msg, { text: text.trim(), edited_at: new Date().toISOString() });
    return json(200, msg);
  }
  const msgRoute = path.match(/^\/api\/procurement\/requests\/(\d+)\/messages\/(\d+)$/);
  if (msgRoute) {
    const reqId = Number(msgRoute[1]);
    const compId = Number(msgRoute[2]);
    const store = threadsFor(state);
    const key = `${reqId}:${compId}`;
    let thread = store.get(key);
    if (!thread) {
      const offerObj = entries
        .flatMap((e) => e.requests)
        .flatMap((r) => r.offers)
        .find((o) => o.company.id === compId);
      thread = {
        company_id: compId,
        company_name: offerObj?.company.name ?? `Компания #${compId}`,
        company_logo_url: offerObj?.company.logo_url ?? null,
        messages: [],
      };
      store.set(key, thread);
    }
    if (method === "GET") {
      for (const m of thread.messages) {
        if (m.sender_role === "company" && !m.read_at) m.read_at = new Date().toISOString();
      }
      return json(200, {
        request_id: reqId,
        company_id: compId,
        messages: thread.messages,
        unread_count: 0,
      });
    }
    if (method === "POST") {
      const payload = await body();
      const msg = {
        id: Date.now(),
        request_id: reqId,
        company_id: compId,
        sender_role: "designer",
        text: payload.text,
        quote_text: payload.quote_text ?? null,
        quote_sender: payload.quote_sender ?? null,
        read_at: null,
        created_at: new Date().toISOString(),
        // Как `ProcurementMessageResponse.files`: сверенные вложения с размером.
        files: (payload.files ?? []).map((file) => ({ ...file, size_bytes: 0 })),
      };
      thread.messages.push(msg);
      return json(201, msg);
    }
  }
}

