"use client";

import { useState } from "react";

import { CatalogOverviewSheet } from "@/components/admin/CatalogOverviewSheet";
import { Icon } from "@/components/icons/Icon";
import type { OverviewTarget } from "@/lib/admin-catalog-overview";

/**
 * «Обзор каталога» в шапке всех товаров: та же шторка, что у категории, но
 * по всему каталогу и без фильтров списка. Фильтры списка отвечают на вопрос
 * «найти товар», обзор — «кто сколько занял», и смешивать их незачем.
 */
export function CatalogOverviewButton() {
  const [target, setTarget] = useState<OverviewTarget | null>(null);
  return (
    <>
      <button
        type="button"
        onClick={() => setTarget({ categoryId: null, name: "Весь каталог" })}
        className="flex h-10 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-gray-200 bg-white px-4 text-sm font-medium text-gray-700 shadow-sm transition-colors hover:bg-gray-50"
      >
        <Icon name="donut_small" className="text-xl" />
        Обзор каталога
      </button>
      <CatalogOverviewSheet target={target} onClose={() => setTarget(null)} />
    </>
  );
}
