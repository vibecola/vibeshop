import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { ProductEditor } from "@/components/product/ProductEditor";
import { apiGetAuthed } from "@/lib/api";
import type { Category } from "@/lib/product";
import { cabinetProductScope } from "@/lib/product-scope";
import { requireCompanyUser } from "@/lib/session";
import { loadVariantTemplate } from "@/lib/variant-template";

export const metadata: Metadata = {
  title: "Добавление товара — Кабинет компании",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AddProductPage({
  searchParams,
}: {
  searchParams: Promise<{ group_id?: string; from?: string }>;
}) {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/add-product");
  const { group_id: groupParam, from: fromParam } = await searchParams;

  // ?group_id= — создаём новый вариант существующей группы. Категорию такой
  // товар не выбирает: она у группы одна.
  const presetGroupId = groupParam && /^\d+$/.test(groupParam) ? Number(groupParam) : null;
  // ?from= — вариант начинается с полей товара, с которого его создали.
  const template = await loadVariantTemplate(cabinetProductScope(), presetGroupId, fromParam);

  // Дерево категорий грузим на сервере — иначе поле появляется на странице
  // с задержкой, уже после того как человек начал заполнять форму.
  const categoriesResult = presetGroupId
    ? null
    : await apiGetAuthed<Category[]>("/api/categories");
  const categories =
    categoriesResult?.status === "authenticated" ? categoriesResult.data : null;

  return (
    <CabinetShell
      user={user}
      company={company}
      emailStatus={emailStatus}
      offline={offline}
      current="/products"
    >
      <ProductEditor
        mode="create"
        initial={null}
        presetGroupId={presetGroupId}
        template={template}
        categories={categories}
      />
    </CabinetShell>
  );
}
