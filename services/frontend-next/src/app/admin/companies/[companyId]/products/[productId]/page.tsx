import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { CabinetProviders } from "@/components/cabinet/CabinetProviders";
import { ProductEditor } from "@/components/product/ProductEditor";
import { apiGetAuthed } from "@/lib/api";
import type { Category, Product } from "@/lib/product";
import { adminProductScope, productLoadEndpoint } from "@/lib/product-scope";
import { requireAdminUser } from "@/lib/session";
import type { CompanyVisibility } from "@/lib/visibility";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Карточка товара компании глазами админа —
 * /admin/companies/{id}/products/{productId}.
 *
 * Та же форма, что у компании на `/edit-product/{id}`. Товар грузится на
 * сервере по админскому адресу `/api/admin/products/{id}`: компанейский
 * `/manage` отдаёт только свои товары, а этот — любой, независимо от
 * публикации, и вместе со всеми вариантами группы.
 *
 * 404 — товара нет. Это именно 404, а не «сервис недоступен»: повторять
 * здесь нечего. Компанию из адреса при этом не сверяем с компанией товара:
 * админ видит любой товар, а сверка означала бы, что человек, попавший сюда
 * по ссылке из переписки, получает 404 вместо карточки.
 */

export const metadata: Metadata = {
  title: "Редактирование товара — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminCompanyProductEditPage({
  params,
}: {
  params: Promise<{ companyId: string; productId: string }>;
}) {
  const { companyId, productId } = await params;
  if (!/^\d+$/.test(companyId) || !/^\d+$/.test(productId)) notFound();

  const path = `/admin/companies/${companyId}/products/${productId}`;
  const { user } = await requireAdminUser(path);
  const scope = adminProductScope(Number(companyId));

  // Товар грузит сервер: форма, которая появляется пустой и заполняется через
  // полсекунды, успевает принять первый ввод и потерять его при подстановке.
  // Дерево категорий — тем же заходом: у товара есть только `category_id`, а
  // поле показывает путь и имя.
  // Карточка компании — тем же заходом: по ней объяснение «почему покупатели
  // не видят товар» называет причины уровня компании. Компания берётся из
  // адреса, а сверяется с товаром: чужая карточка назвала бы чужие причины,
  // и тогда лучше не называть никаких.
  const [result, categoriesResult, companyResult] = await Promise.all([
    apiGetAuthed<Product>(productLoadEndpoint(scope, productId)),
    apiGetAuthed<Category[]>("/api/categories"),
    apiGetAuthed<CompanyVisibility>(`/api/companies/${companyId}/admin`),
  ]);
  const categories =
    categoriesResult.status === "authenticated" ? categoriesResult.data : null;
  const company =
    companyResult.status === "authenticated" &&
    result.status === "authenticated" &&
    result.data.company_id === Number(companyId)
      ? companyResult.data
      : null;

  if (result.status === "not_found") notFound();

  return (
    <AdminShell user={user} current="/admin/companies">
      <CabinetProviders user={user}>
        {result.status === "authenticated" ? (
          <ProductEditor
            mode="edit"
            initial={result.data}
            presetGroupId={null}
            categories={categories}
            scope={scope}
            company={company}
          />
        ) : (
          <PageColumn width="wide" className="items-center justify-center text-center">
            <span
              className="material-symbols-outlined text-red-400"
              style={{ fontSize: 48 }}
            >
              error_outline
            </span>
            <div className="flex flex-col gap-1">
              <p className="font-semibold text-[#111418] dark:text-white">
                Не удалось загрузить товар
              </p>
              <p className="text-sm text-[#617589] dark:text-gray-400">
                Сервис временно недоступен. Обновите страницу через минуту: данные товара
                не пострадали.
              </p>
            </div>
            <a
              href={scope.listHref}
              className="text-primary hover:text-primary-dark text-sm font-semibold transition-colors"
            >
              Вернуться к товарам компании
            </a>
          </PageColumn>
        )}
      </CabinetProviders>
    </AdminShell>
  );
}
