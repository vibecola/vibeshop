import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { CabinetProviders } from "@/components/cabinet/CabinetProviders";
import { ProductEditor } from "@/components/product/ProductEditor";
import { apiGetAuthed } from "@/lib/api";
import type { Category } from "@/lib/product";
import { adminProductScope } from "@/lib/product-scope";
import { requireAdminUser } from "@/lib/session";
import { loadVariantTemplate } from "@/lib/variant-template";

/**
 * Новый товар от имени компании — /admin/companies/{id}/products/new.
 *
 * Форма та же, что у компании на `/add-product`; различаются только адреса, и
 * приезжают они областью `lib/product-scope.ts`. Создание уходит в
 * `POST /api/admin/products` вместе с `company_id`: сессия админа компанию не
 * подсказывает, и без неё сервер отвечает 400.
 *
 * Провайдеры здесь `CabinetProviders`, а не `UiProviders`: редактору нужен ещё
 * и контекст вошедшего (`useCabinetUser` — событие «товар опубликован» в
 * трекере). Компания в нём `null` — у админа её нет; ту, чей товар правим,
 * форма берёт из области, а не из контекста.
 */

export const metadata: Metadata = {
  title: "Добавление товара — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminCompanyProductNewPage({
  params,
  searchParams,
}: {
  params: Promise<{ companyId: string }>;
  searchParams: Promise<{ group_id?: string; from?: string }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();

  const { user } = await requireAdminUser(`/admin/companies/${companyId}/products/new`);
  const scope = adminProductScope(Number(companyId));
  const { group_id: groupParam, from: fromParam } = await searchParams;

  // ?group_id= — новый вариант существующей группы. Категорию такой товар не
  // выбирает: она у группы одна.
  const presetGroupId = groupParam && /^\d+$/.test(groupParam) ? Number(groupParam) : null;
  // ?from= — вариант начинается с полей товара, с которого его создали.
  const template = await loadVariantTemplate(scope, presetGroupId, fromParam);

  // Дерево категорий грузим на сервере — иначе поле появляется на странице
  // с задержкой, уже после того как человек начал заполнять форму.
  const categoriesResult = presetGroupId
    ? null
    : await apiGetAuthed<Category[]>("/api/categories");
  const categories =
    categoriesResult?.status === "authenticated" ? categoriesResult.data : null;

  return (
    <AdminShell user={user} current="/admin/companies">
      <CabinetProviders user={user}>
        <ProductEditor
          mode="create"
          initial={null}
          presetGroupId={presetGroupId}
          template={template}
          categories={categories}
          scope={scope}
        />
      </CabinetProviders>
    </AdminShell>
  );
}
