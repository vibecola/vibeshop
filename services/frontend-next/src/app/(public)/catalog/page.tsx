/* eslint-disable @next/next/no-img-element */
import type { Metadata } from "next";
import Link from "next/link";

import { JsonLd } from "@/components/JsonLd";
import { loadCategoryTree, productCount, type PublicCategory } from "@/lib/public-categories";
import { breadcrumbs } from "@/lib/schema";
import { publicMetadata } from "@/lib/seo";

import { PublicFrame } from "../components/PublicFrame";

/**
 * Корень каталога: все разделы с товарами и их подкатегории.
 *
 * Это страница-хаб: с неё краулер доходит до каждой категории за один шаг, а с
 * категории — до каждого товара. До неё `/catalog` отвечал 404, и товары
 * находились только через sitemap.
 *
 * **Рендер на каждый запрос, а не ISR.** На `next build` поиска нет: страница
 * с `revalidate` пререндерилась бы без разделов (или роняла сборку), и пустой
 * каталог висел бы в кэше до первой перерисовки — та же дыра, что была у
 * карты сайта. Дерево и так держится в кэше модуля, запрос к поиску один раз
 * в десять минут. Поиск не ответил — 5xx, а не пустой каталог в индексе.
 */
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  ...publicMetadata({
    path: "/catalog",
    title: "Каталог товаров для ремонта и интерьера — Благоустрой",
    description:
      "Отделочные материалы, мебель, освещение, сантехника и декор от магазинов и производителей. Цены, фото и характеристики в каталоге «Благоустрой».",
  }),
  robots: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1 },
};

/** Подкатегорий под разделом видно сразу. Остальные — по ссылке на раздел. */
const CHILDREN_SHOWN = 8;

export default async function CatalogPage() {
  const tree = await loadCategoryTree();
  if (!tree) throw new Error("Typesense не отдал дерево категорий");
  const roots = tree.roots
    .map((id) => tree.byId.get(id))
    .filter((root): root is PublicCategory => Boolean(root));

  return (
    <PublicFrame trail={["Каталог"]}>
      <JsonLd data={breadcrumbs([["Каталог", "/catalog"]])} />

      <header className="mb-8 flex flex-col gap-2">
        <h1 className="text-[26px] font-bold leading-[1.2] tracking-[-0.02em] md:text-[34px]">
          Каталог товаров для ремонта и интерьера
        </h1>
        <p className="text-base text-neutral-text-secondary">
          Товары магазинов и производителей: от отделочных материалов до мебели и света.
        </p>
      </header>

      <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {roots.map((root) => {
          const children = root.children
            .map((id) => tree.byId.get(id))
            .filter((child): child is PublicCategory => Boolean(child));
          const rest = children.length - CHILDREN_SHOWN;
          return (
            <li
              key={root.id}
              className="flex flex-col gap-3 rounded-2xl border border-neutral-border bg-white p-5"
            >
              <Link href={root.path} className="group flex items-center gap-3.5">
                {root.thumbnail ? (
                  <img
                    src={root.thumbnail}
                    alt=""
                    loading="lazy"
                    className="size-14 shrink-0 rounded-xl bg-[#eef0f2] object-cover"
                  />
                ) : null}
                <span className="flex min-w-0 flex-col">
                  <span className="text-lg font-bold leading-snug transition-colors duration-fast ease-out group-hover:text-primary">
                    {root.name}
                  </span>
                  <span className="text-sm text-neutral-text-secondary">
                    {productCount(root.count)}
                  </span>
                </span>
              </Link>
              {children.length ? (
                <ul className="flex flex-col gap-1.5 text-sm">
                  {children.slice(0, CHILDREN_SHOWN).map((child) => (
                    <li key={child.id}>
                      <Link
                        href={child.path}
                        className="transition-colors duration-fast ease-out hover:text-primary"
                      >
                        {child.name}
                      </Link>
                    </li>
                  ))}
                  {rest > 0 ? (
                    <li>
                      <Link href={root.path} className="font-bold text-primary">
                        Ещё {rest}
                      </Link>
                    </li>
                  ) : null}
                </ul>
              ) : null}
            </li>
          );
        })}
      </ul>
    </PublicFrame>
  );
}
