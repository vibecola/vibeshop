/**
 * Заказы компании — для сканера QR покупателя (NEC-515).
 *
 * Поля взяты из `OrderListItem` и `OrderDetailResponse` в
 * api-server/app/models/orders.py и из типов в `src/lib/orders.ts`, а не
 * написаны по виду экрана. Денежные поля строками: api-server отдаёт их из
 * Decimal.
 *
 * `customer_qr_code` не выдуман: это `account_qr_code(customer_id)` из
 * api-server/app/utils/short_code.py, посчитанный для id 1, 2 и 3. Подставь
 * сюда произвольные буквы, и тест сторожил бы код, которого настоящий сервер
 * не отдаст; совпадение формулы с QR приложения сторожит
 * `tests/test_orders_models.py` там же.
 */

import { COMPANY_ID, company } from "./identity.mjs";

/** Покупатель с заказом к выдаче: код из его QR. */
export const PICKUP_CUSTOMER = { code: "yizerum", name: "Иван Петров" };

const base = {
  company_id: COMPANY_ID,
  delivery_address: null,
  delivery_geo: null,
  delivery_date: null,
  customer_comment: null,
  manager_comment: null,
  callback_scheduled_at: null,
  created_at: "2026-09-10T09:00:00Z",
  updated_at: "2026-09-11T09:00:00Z",
};

export const orders = [
  {
    ...base,
    id: 501,
    company_order_number: 1,
    customer_id: 1,
    customer_qr_code: "yizerum",
    status: "ready_for_pickup",
    type: "pickup",
    customer_name: "Иван Петров",
    phone: "+79990000001",
    total_amount: "12400.00",
  },
  {
    ...base,
    id: 502,
    company_order_number: 2,
    customer_id: 1,
    customer_qr_code: "yizerum",
    status: "completed",
    type: "pickup",
    customer_name: "Иван Петров",
    phone: "+79990000001",
    total_amount: "3100.00",
    updated_at: "2026-09-05T09:00:00Z",
  },
  {
    ...base,
    id: 503,
    company_order_number: 3,
    customer_id: 2,
    customer_qr_code: "okttkct",
    status: "awaiting_call",
    type: "delivery",
    customer_name: "Мария Соколова",
    phone: "+79990000002",
    total_amount: "8900.00",
    delivery_address: "Москва, ул. Лесная, 5",
  },
  {
    ...base,
    id: 504,
    company_order_number: 4,
    customer_id: 3,
    customer_qr_code: "emoicla",
    status: "preparing",
    type: "pickup",
    customer_name: "Олег Смирнов",
    phone: "+79990000003",
    total_amount: "45000.00",
  },
];

/** `CompanyOrdersStats`: счёт по тем же заказам, `total_active` — всё, кроме отменённых. */
export const stats = {
  new: 0,
  awaiting_call: 1,
  callback: 0,
  in_work: 1,
  completed: 1,
  total_active: 4,
};

/** Деталь заказа: строка списка плюс состав и пустые истории. */
export function detailOf(order) {
  return {
    ...order,
    company: { id: COMPANY_ID, name: company.name, logo_thumbnail: null },
    items: [
      {
        id: order.id * 10,
        product_id: 11,
        quantity: "1",
        unit_price: order.total_amount,
        line_total: order.total_amount,
        product_snapshot: { name: "Стул «Ясень»", sku: "CH-11", unit: "шт", avatar_url: null },
        created_at: order.created_at,
      },
    ],
    history: [],
    history_count: 0,
    calls: [],
    calls_count: 0,
    item_changes: [],
    item_changes_count: 0,
    other_orders: [],
    other_orders_count: 0,
  };
}
