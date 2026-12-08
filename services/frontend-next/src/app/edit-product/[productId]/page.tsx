import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { ProductEditor } from "@/components/product/ProductEditor";
import { apiGetAuthed } from "@/lib/api";
import type { Category, Product } from "@/lib/product";
import { requireCompanyUser } from "@/lib/session";
import { PageColumn } from "@/components/cabinet/PageColumn";

export const metadata: Metadata = {
  title: "Редактирование товара — Кабинет компании",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function EditProductPage({
  params,
}: {
  params: Promise<{ productId: string }>;
}) {
  const { productId } = await params;
  if (!/^\d+$/.test(productId)) notFound();

  const { user, company, emailStatus, offline } = await requireCompanyUser(
    `/edit-product/${productId}`,
  );

  // Товар грузит сервер: гейт всё равно уже сходил в api-server, а форма,
  // которая появляется пустой и заполняется через полсекунды, успевает
  // принять первый ввод и потерять его при подстановке данных.
  // Дерево категорий — оттуда же и тем же запросом: у товара есть только
  // `category_id`, а поле показывает путь и имя. Загруженное из браузера, оно
  // приезжало после первой отрисовки, и категория «появлялась» на пустом месте.
  const [result, categoriesResult] = await Promise.all([
    apiGetAuthed<Product>(`/api/products/${productId}/manage`),
    apiGetAuthed<Category[]>("/api/categories"),
  ]);
  const categories =
    categoriesResult.status === "authenticated" ? categoriesResult.data : null;

  // 404 — товар удалён или принадлежит другой компании. Это именно 404, а не
  // «сервис недоступен»: повторять здесь нечего.
  if (result.status === "not_found") notFound();

  return (
    <CabinetShell
      user={user}
      company={company}
      emailStatus={emailStatus}
      offline={offline}
      current="/products"
    >
      {result.status === "authenticated" ? (
        <ProductEditor
          mode="edit"
          initial={result.data}
          presetGroupId={null}
          categories={categories}
        />
      ) : (
        <PageColumn width="wide" className="items-center justify-center text-center">
          <span className="material-symbols-outlined text-red-400" style={{ fontSize: 48 }}>
            error_outline
          </span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-[#111418] dark:text-white">
              Не удалось загрузить товар
            </p>
            <p className="text-sm text-[#617589] dark:text-gray-400">
              Сервис временно недоступен. Обновите страницу через минуту — данные товара не
              пострадали.
            </p>
          </div>
          <a
            href="/products"
            className="text-primary hover:text-primary-dark text-sm font-semibold transition-colors"
          >
            Вернуться к товарам
          </a>
        </PageColumn>
      )}
    </CabinetShell>
  );
}
