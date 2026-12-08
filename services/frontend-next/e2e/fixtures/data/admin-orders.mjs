/**
 * Заказы площадки — ответы `/api/admin/orders*`.
 *
 * Числа выдуманы, формы — нет: они списаны с `app/models/admin_orders.py` и
 * `app/models/orders.py`, а не с вида экрана. Расхождение фикстуры с сервером
 * иначе даёт зелёный прогон на контракте, которого нет.
 */

const COMPANIES = {
  tile: { id: 7, name: "ПлиткаСтрой", logo_thumbnail: null },
  santeh: { id: 12, name: "СанТехМир", logo_thumbnail: null },
};

function order(overrides) {
  return {
    id: 1024,
    // Номер внутри компании (миграция 181): крупно в строке и в карточке.
    company_order_number: 7,
    customer_id: 51,
    customer_qr_code: "yizerum",
    company_id: COMPANIES.tile.id,
    status: "new",
    type: "delivery",
    customer_name: "Иван Петров",
    delivery_address: "Москва, Тверская 1",
    delivery_geo: null,
    delivery_date: null,
    phone: "+79991234567",
    customer_comment: null,
    manager_comment: null,
    total_amount: "15000.00",
    callback_scheduled_at: null,
    created_at: "2026-09-17T09:12:00Z",
    updated_at: "2026-09-17T09:12:00Z",
    company: COMPANIES.tile,
    items_count: 3,
    is_load_test: false,
    ...overrides,
  };
}

export const ORDERS_PAGE = {
  items: [
    order({}),
    order({
      id: 1025,
      company_order_number: 3,
      company_id: COMPANIES.santeh.id,
      company: COMPANIES.santeh,
      status: "callback_scheduled",
      customer_name: "Мария Сидорова",
      phone: "+79997776655",
      total_amount: "900.00",
      // Перезвон в прошлом: строка обязана назвать его просроченным.
      callback_scheduled_at: "2026-09-18T07:00:00Z",
      created_at: "2026-09-18T06:00:00Z",
      updated_at: "2026-09-18T06:30:00Z",
      items_count: 1,
    }),
    order({
      id: 1026,
      // Заказ старше миграции 181: номера нет, строка называет его id.
      company_order_number: null,
      status: "completed",
      customer_name: null,
      total_amount: "4200.50",
      created_at: "2026-09-09T12:00:00Z",
      updated_at: "2026-09-10T12:00:00Z",
      items_count: 2,
    }),
  ],
  total: 3,
  page: 1,
  page_size: 30,
  pages: 1,
};

/** Вторая страница: её отдают, только когда `page=2` правда предъявлен. */
export const ORDERS_PAGE_TWO = {
  items: [order({ id: 900, company_order_number: 1, customer_name: "Второй экран", total_amount: "100.00" })],
  total: 33,
  page: 2,
  page_size: 30,
  pages: 2,
};

/** Та же лента, но с нагрузочным заказом: его просят флажком. */
export const ORDERS_WITH_TEST = {
  ...ORDERS_PAGE,
  items: [
    ...ORDERS_PAGE.items,
    order({ id: 1027, company_order_number: 8, customer_name: "k6 нагрузка", is_load_test: true, total_amount: "1.00" }),
  ],
  total: 4,
};

export const EMPTY_PAGE = { items: [], total: 0, page: 1, page_size: 30, pages: 1 };

export const STATS = {
  totals: {
    orders: 4120,
    active: 217,
    new: 31,
    awaiting_call: 64,
    in_work: 122,
    completed: 3640,
    cancelled: 263,
    stuck: 7,
    overdue_callback: 12,
    companies: 84,
    customers: 2910,
    revenue: "18402300.00",
    avg_check: "5055.58",
    cancel_rate: 0.0674,
  },
  period: {
    days: 30,
    orders: 412,
    revenue: "1840230.00",
    completed: 364,
    cancelled: 26,
    companies: 41,
    customers: 298,
    avg_check: "5055.58",
    orders_prev: 388,
  },
  by_status: { new: 31, callback_scheduled: 18, completed: 3640, cancelled: 263 },
  by_type: { delivery: 3011, pickup: 1109 },
  daily: [
    { day: "2026-09-17", orders: 14, amount: "70233.00" },
    { day: "2026-09-18", orders: 9, amount: "41000.00" },
    { day: "2026-09-19", orders: 0, amount: "0" },
  ],
  top_companies: [
    {
      id: COMPANIES.tile.id,
      name: COMPANIES.tile.name,
      orders: 96,
      amount: "480100.00",
      active: 12,
      completed: 80,
      cancelled: 4,
    },
  ],
  generated_at: "2026-09-19T13:25:00Z",
};

/**
 * Сводка, в которой ещё ничего не завершилось: средний чек и доля отмен
 * приезжают `null`. Ноль на их месте был бы враньём, и экран обязан это
 * показать словами.
 */
export const STATS_UNKNOWN = {
  ...STATS,
  totals: { ...STATS.totals, completed: 0, cancelled: 0, avg_check: null, cancel_rate: null },
  period: { ...STATS.period, completed: 0, cancelled: 0, avg_check: null },
};

export const COMPANIES_LIST = {
  items: [
    {
      id: COMPANIES.tile.id,
      name: COMPANIES.tile.name,
      orders: 96,
      active: 12,
      last_order_at: "2026-09-19T08:40:00Z",
    },
    {
      id: COMPANIES.santeh.id,
      name: COMPANIES.santeh.name,
      orders: 18,
      active: 3,
      last_order_at: "2026-09-18T06:00:00Z",
    },
  ],
  total: 2,
};

export const ORDER_DETAIL = {
  ...order({}),
  items: [
    {
      id: 5,
      product_id: 300,
      quantity: "2",
      unit_price: "7500.00",
      line_total: "15000.00",
      product_snapshot: { name: "Плитка «Марсель»", sku: "PL-1", unit: "м2", avatar_url: null },
      created_at: "2026-09-17T09:12:00Z",
    },
  ],
  history: [
    {
      id: 1,
      order_id: 1024,
      from_status: null,
      to_status: "new",
      changed_by_role: "customer",
      changed_by_company_user_id: null,
      changed_by_customer_id: 51,
      comment: null,
      call_id: null,
      created_at: "2026-09-17T09:12:00Z",
    },
  ],
  history_count: 1,
  calls: [],
  calls_count: 0,
  item_changes: [],
  item_changes_count: 0,
  other_orders: [],
  other_orders_count: 0,
};
