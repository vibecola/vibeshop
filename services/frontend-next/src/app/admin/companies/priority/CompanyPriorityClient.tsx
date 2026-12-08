"use client";

import { PriorityBoard } from "@/components/admin/PriorityBoard";
import { COMPANY_PRIORITY_SCOPE } from "@/lib/admin-priority";

/**
 * Приоритет компаний — порт admin_static/js/admin-company-priority.js.
 *
 * Своего кода у экрана нет: очередь, поиск и сохранение общие со специалистами
 * (`components/admin/PriorityBoard`), различия приезжают областью. Обёртка
 * нужна ровно затем, что область несёт функцию `toCard`, а функции границу
 * «сервер → клиент» не пересекают: страница передать её не может, а этот файл
 * уже клиентский и берёт её сам.
 */

export function CompanyPriorityClient() {
  return <PriorityBoard scope={COMPANY_PRIORITY_SCOPE} />;
}
