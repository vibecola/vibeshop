import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { CompanyCrumbs } from "@/components/admin/CompanyCrumbs";
import { ProductsClient } from "@/app/products/ProductsClient";
import { apiGetAuthed } from "@/lib/api";
import { adminProductScope } from "@/lib/product-scope";
import { initialProductsQuery } from "@/lib/products";
import { requireAdminUser } from "@/lib/session";
import { companyHiddenReasons, type CompanyVisibility } from "@/lib/visibility";

/**
 * Товары одной компании глазами админа — /admin/companies/{id}/products.
 *
 * Тот же экран, что компания открывает у себя на `/products`, только про
 * чужой каталог: те же вкладки статуса, та же лента, та же шторка фильтров.
 * Второй список товаров разошёлся бы с первым на первой же правке — а
 * расходиться им нельзя как раз здесь, потому что сюда приходят разбираться,
 * почему компания видит у себя не то, что видит поддержка.
 *
 * Листают его так же, как в кабинете: лента на телефоне, страницы на широком
 * экране. **Фильтры и характеристики появились** — их у старого админского
 * экрана не было вовсе, при том что вопрос «а сколько у них черновиков» здесь
 * задают чаще, чем в кабинете.
 *
 * Объяснение «покупатели не видят товары» админ видит то же, что компания
 * (NEC-412): слова в `lib/visibility.ts` написаны нейтрально, а без них жёлтые
 * плашки на всех плитках разом ничего бы админу не объяснили. Карточку
 * компании гейт админа не приносит, поэтому она спрашивается здесь; не
 * ответила — причин нет, и баннера тоже.
 *
 * Нечисловой id отсекается сразу, по той же причине, что и в карточке компании.
 */

export const metadata: Metadata = {
  title: "Товары компании — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCompanyProductsPage({
  params,
  searchParams,
}: {
  params: Promise<{ companyId: string }>;
  searchParams: Promise<{
    folder?: string | string[];
    status?: string | string[];
    page?: string | string[];
  }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();

  const { user } = await requireAdminUser(`/admin/companies/${companyId}/products`);
  const id = Number(companyId);
  const companyResult = await apiGetAuthed<CompanyVisibility>(`/api/companies/${id}/admin`);
  const hiddenReasons =
    companyResult.status === "authenticated" ? companyHiddenReasons(companyResult.data) : [];

  return (
    <AdminShell user={user} current="/admin/companies">
      <ProductsClient
        initialQuery={initialProductsQuery(await searchParams)}
        scope={adminProductScope(id)}
        hiddenReasons={hiddenReasons}
        hiddenTitle="Покупатели не видят товары этой компании"
        title="Товары компании"
        intro="Каталог компании целиком: и опубликованное, и черновики. Тот же экран, что видит она сама."
        breadcrumbs={<CompanyCrumbs key="crumbs" companyId={id} current="Товары" />}
        actions={
          <>
            <a
              href={`/admin/companies/${id}/catalog-import`}
              className="flex h-10 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-gray-200 bg-white px-5 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50"
            >
              <span className="material-symbols-outlined text-xl">upload_file</span>
              Импорт каталога
            </a>
            <a
              href={`/admin/companies/${id}`}
              className="flex h-10 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-gray-200 bg-white px-5 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50"
            >
              <span className="material-symbols-outlined text-xl">storefront</span>
              Профиль
            </a>
          </>
        }
      />
    </AdminShell>
  );
}
