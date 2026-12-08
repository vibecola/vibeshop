import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { RequestClient } from "@/components/company-procurement/RequestClient";
import { apiGetAuthed } from "@/lib/api";
import type { CompanyRequest } from "@/lib/procurement-company";
import { EmptyCard, LockedScreen } from "@/components/expert-procurement/ui";
import { requireCompanyUser } from "@/lib/session";

/** Метка перехода из письма или уведомления. */
const LINK_SOURCES = new Set(["email", "push"]);

export type RequestPageProps = {
  params: Promise<{ requestId: string }>;
  searchParams: Promise<{
    from?: string | string[];
    company?: string | string[];
    chat?: string | string[];
    returnTo?: string | string[];
  }>;
};

function listPath(value: string | string[] | undefined) {
  if (typeof value !== "string") return "/procurement";
  const pathname = value.split("?")[0];
  return pathname === "/procurement" || pathname === "/requests" ? value : "/procurement";
}

export async function RequestPage({ params, searchParams, editing = false }: RequestPageProps & { editing?: boolean }) {
  const { requestId } = await params;
  const { from: rawFrom, company: rawCompany, chat, returnTo } = await searchParams;
  const from = typeof rawFrom === "string" && LINK_SOURCES.has(rawFrom) ? rawFrom : null;
  const query = from ? `?from=${from}` : "";
  const validId = /^[1-9]\d{0,9}$/.test(requestId);
  const companyId = from === "email" && typeof rawCompany === "string" && /^[1-9]\d{0,9}$/.test(rawCompany)
    ? rawCompany
    : null;
  const listHref = listPath(returnTo);
  const base = `/procurement/${validId ? requestId : "0"}`;
  const detailSearch = new URLSearchParams();
  if (listHref !== "/procurement") detailSearch.set("returnTo", listHref);
  const returnQuery = detailSearch.size ? `?${detailSearch}` : "";
  const detailHref = `${base}${returnQuery}`;
  const editHref = `${base}/edit${returnQuery}`;
  if (from) detailSearch.set("from", from);
  if (companyId) detailSearch.set("company", companyId);
  if (chat === "1") detailSearch.set("chat", "1");
  const path = `${base}${editing ? "/edit" : ""}${detailSearch.size ? `?${detailSearch}` : ""}`;
  const accountPicker = from && validId
    ? `/login?choose=company&next=${encodeURIComponent(path)}`
    : null;
  const { user, company, emailStatus, offline } = await requireCompanyUser(
    path,
    accountPicker ? { accountPicker, companyId } : undefined,
  );
  const locked = company?.is_verified === false || company?.is_published === false;
  const valid = !locked && validId && (!companyId || String(company?.id) === companyId);
  const loaded = valid
    ? await apiGetAuthed<CompanyRequest>(`/api/procurement/company/requests/${requestId}${query}`)
    : null;
  const request = loaded?.status === "authenticated" ? loaded.data : null;
  // Телефон обновляется в браузере, чтобы отозванный контакт исчез из DOM целиком,
  // включая данные, сериализованные Next.js при первой отрисовке.
  const initial = request ? { ...request, contact: { ...request.contact, phone: null } } : null;

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/procurement"
      emailStatus={emailStatus}
      offline={offline}
    >
      <div className="flex min-w-0 flex-1 flex-col bg-proc-page">
        {locked ? (
          <LockedScreen audience="company" />
        ) : accountPicker && loaded?.status === "not_found" ? (
          <EmptyCard
            title="Заявка недоступна для этого аккаунта"
            text="Если письмо пришло на почту другой компании, войдите в её аккаунт."
          >
            <a className="inline-flex min-h-11 items-center rounded-lg bg-primary px-4 font-semibold text-white" href={accountPicker}>
              Сменить аккаунт
            </a>
          </EmptyCard>
        ) : companyId && !valid && validId ? (
          <EmptyCard title="Не удалось проверить аккаунт компании">
            <a className="inline-flex min-h-11 items-center rounded-lg bg-primary px-4 font-semibold text-white" href={path}>
              Повторить
            </a>
          </EmptyCard>
        ) : (
          <RequestClient
            key={`${requestId}:${editing}`}
            editing={editing}
            listHref={listHref}
            detailHref={detailHref}
            editHref={editHref}
            requestId={valid && loaded?.status !== "not_found" ? Number(requestId) : null}
            initial={initial}
          />
        )}
      </div>
    </CabinetShell>
  );
}
