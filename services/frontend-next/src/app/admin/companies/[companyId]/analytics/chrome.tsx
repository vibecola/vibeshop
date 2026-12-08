import Link from "next/link";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { AnalyticsScopeProvider } from "@/components/analytics/scope";
import { apiGetAuthed } from "@/lib/api";
import { adminScope } from "@/lib/analytics-scope";
import { requireAdminUser, type User } from "@/lib/session";

/**
 * Общая часть пяти админских экранов аналитики.
 *
 * Экраны те же, что в кабинете компании: и разметка, и запросы, и правило
 * «`null` — это не ноль» живут в одном месте, а админский маршрут только
 * подставляет `company_id` из адреса и другую область ссылок. Права проверяет
 * api-server — `_authorize` в `services/api-server/app/services/company_analytics.py`
 * пропускает админа к любой компании и отказывает всем остальным, — поэтому
 * здесь достаточно гейта `requireAdminUser`: он решает, кого пускать на
 * страницу, а не какие числа показывать.
 *
 * Имя компании тянется отдельным запросом ради шапки. 404 от него — это
 * «компании нет», и страница обязана ответить тем же: рисовать аналитику
 * несуществующего id значило бы показывать пустые графики вместо ответа.
 */

export async function openAdminAnalytics(
  raw: string,
  path: string,
): Promise<{ companyId: number; user: User; companyName: string | null }> {
  // Нечисловой id до api-server не доводим: компании с таким номером быть не
  // может, и ответ — 404 сразу, без похода на сервер.
  if (!/^\d+$/.test(raw)) notFound();
  const companyId = Number(raw);

  const { user } = await requireAdminUser(path);

  const company = await apiGetAuthed<{ id: number; name: string | null }>(
    `/api/companies/${companyId}/admin`,
  );
  if (company.status === "not_found") notFound();

  return { companyId, user, companyName: company.data?.name ?? null };
}

/**
 * Каркас страницы: сайдбар админки, крошки и область ссылок раздела.
 *
 * Собственной шапки здесь нет — её рисует сам экран аналитики (заголовок с
 * периодом на сводной, «назад» на страницах объектов). Второй заголовок над
 * ними читался бы как другая страница.
 */
export function AdminAnalyticsChrome({
  user,
  companyId,
  companyName,
  crumb,
  children,
}: {
  user: User;
  companyId: number;
  companyName: string | null;
  /** Последняя крошка: «Аналитика», «Товары», «Ролики». */
  crumb: string;
  children: React.ReactNode;
}) {
  return (
    <AdminShell user={user} current="/admin/companies">
      {/* Верхний отступ на телефоне не нужен: под крошками стоит `PageColumn`
          со своим `pt-4`, и два отступа складывались в пустую полосу. */}
      <div className="mx-auto w-full max-w-page px-4 pt-0 md:px-8 md:pt-2">
        <nav className="flex flex-wrap items-center gap-x-1.5 text-sm text-neutral-text-secondary">
          <Link
            href="/admin/companies"
            className="inline-flex min-h-10 items-center transition-colors hover:text-primary"
          >
            Компании
          </Link>
          <span className="material-symbols-outlined text-base">chevron_right</span>
          <Link
            href={`/admin/companies/${companyId}`}
            className="inline-flex min-h-10 min-w-0 max-w-full items-center truncate transition-colors hover:text-primary"
          >
            {companyName || `Компания ${companyId}`}
          </Link>
          <span className="material-symbols-outlined text-base">chevron_right</span>
          <span className="font-medium text-neutral-text">{crumb}</span>
        </nav>
      </div>

      <AnalyticsScopeProvider scope={adminScope(companyId)}>{children}</AnalyticsScopeProvider>
    </AdminShell>
  );
}
