import type { Metadata } from "next";
import { notFound, permanentRedirect } from "next/navigation";

import { pagePath } from "@/lib/calculator-agent";
import { isCalculatorKind, parseCalculatorPath, resolveCalculatorKind } from "@/lib/calculators";

import { CalculatorView, calculatorMetadata } from "../../CalculatorPageView";

/**
 * Расчёт с параметрами в пути: `/calculators/tile/4/3/surface-walls/pack_area-1.5`.
 *
 * Для читалок, которые отбрасывают `?` (так Алиса получала пустую форму):
 * сервер считает по пути и отдаёт готовую страницу с ответом словами в начале.
 * Как читается путь — `queryFromPath` в `lib/calculators.ts`. `?`-параметры
 * тоже читаются, путь важнее.
 */

type Props = {
  params: Promise<{ kind: string; path: string[] }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export const dynamic = "force-dynamic";

export async function generateMetadata({ params, searchParams }: Props): Promise<Metadata> {
  const { kind, path } = await params;
  if (!isCalculatorKind(kind)) return {};
  return calculatorMetadata(kind, parseCalculatorPath(kind, path, await searchParams));
}

export default async function CalculatorPathPage({ params, searchParams }: Props) {
  const { kind, path } = await params;
  if (!isCalculatorKind(kind)) {
    // `/calculators/plitka/20/30` — тот же расчёт под основным именем.
    const alias = resolveCalculatorKind(kind);
    if (alias == null) notFound();
    permanentRedirect(`${pagePath(alias)}/${path.join("/")}`);
  }
  return <CalculatorView kind={kind} parsed={parseCalculatorPath(kind, path, await searchParams)} />;
}
