import type { Metadata } from "next";
import { notFound, permanentRedirect } from "next/navigation";

import { CALCULATOR_PAGES } from "@/content/calculators";
import { pagePath } from "@/lib/calculator-agent";
import { isCalculatorKind, parseCalculatorQuery, resolveCalculatorKind } from "@/lib/calculators";

import { CalculatorView, calculatorMetadata } from "../CalculatorPageView";

/**
 * Страница калькулятора: `/calculators/wallpaper`, `tile`, `floor`, `paint`,
 * с параметрами после `?` или без них. Те же параметры путём —
 * `[...path]/page.tsx`; сама страница — `CalculatorPageView.tsx`.
 *
 * Слаги те же, что `CalculatorKind.slug` в приложении (`floor` — это ламинат,
 * кварцвинил и паркет).
 */

type Props = {
  params: Promise<{ kind: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

/** Синонимы (`laminate`, `oboi`) доходят до страницы и уводятся редиректом. */
export const dynamicParams = true;

export function generateStaticParams() {
  return CALCULATOR_PAGES.map((page) => ({ kind: page.kind }));
}

export async function generateMetadata({ params, searchParams }: Props): Promise<Metadata> {
  const { kind } = await params;
  if (!isCalculatorKind(kind)) return {};
  return calculatorMetadata(kind, parseCalculatorQuery(kind, await searchParams));
}

export default async function CalculatorPage({ params, searchParams }: Props) {
  const { kind } = await params;
  const query = await searchParams;
  if (!isCalculatorKind(kind)) {
    const alias = resolveCalculatorKind(kind);
    if (alias == null) notFound();
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (typeof value === "string") search.set(key, value);
    }
    const tail = search.toString();
    permanentRedirect(`${pagePath(alias)}${tail ? `?${tail}` : ""}`);
  }
  return <CalculatorView kind={kind} parsed={parseCalculatorQuery(kind, query)} />;
}
