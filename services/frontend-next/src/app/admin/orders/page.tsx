import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { OrdersAdminClient } from "./OrdersAdminClient";

/**
 * Заказы площадки — /admin/orders.
 *
 * Предшественницы на половине FastAPI нет: заказы были видны только компании в
 * своём кабинете (`/orders`), а «сколько у нас заказов вообще» и «чей это
 * заказ» можно было узнать только запросом в базу руками.
 *
 * Гейт обязателен: экран показывает телефоны и адреса покупателей всей
 * площадки, и каркас страницы не должен появляться у гостя, даже если ручки и
 * так админские.
 *
 * Содержимое грузится в браузере: отбор переключают постоянно, и первый такой
 * поход встал бы перед TTFB ради страницы, которую тут же перезапросят. Та же
 * причина, что у /admin/activity.
 *
 * `Suspense` вокруг клиента обязателен: он читает `useSearchParams`, а без
 * границы ожидания такая страница на сборке уезжает в полностью клиентский
 * рендер.
 */

export const metadata: Metadata = {
  title: "Заказы — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminOrdersPage() {
  const { user } = await requireAdminUser("/admin/orders");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/orders">
        <Suspense fallback={null}>
          <OrdersAdminClient />
        </Suspense>
      </AdminShell>
    </UiProviders>
  );
}
