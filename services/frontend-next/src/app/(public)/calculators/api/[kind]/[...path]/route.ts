import { resolveCalculatorKind, parseCalculatorPath } from "@/lib/calculators";
import { JSON_HEADERS, calculatorPayload, calculatorsIndex } from "@/lib/calculator-agent";

/**
 * JSON с параметрами в пути: `/calculators/api/tile/4/3/pack_area-1.44` — тот же
 * разбор, что у страницы `/calculators/tile/4/3/…` (`queryFromPath`).
 */
export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ kind: string; path: string[] }> }) {
  const { kind: requested, path } = await params;
  const kind = resolveCalculatorKind(requested);
  if (kind == null) {
    return new Response(
      JSON.stringify({ ok: false, message: `Нет калькулятора «${requested}». Есть: wallpaper, tile, floor, paint.`, ...calculatorsIndex() }),
      { status: 404, headers: JSON_HEADERS },
    );
  }
  const search = Object.fromEntries(new URL(request.url).searchParams);
  const payload = calculatorPayload(parseCalculatorPath(kind, path, search));
  return new Response(JSON.stringify(payload, null, 2), {
    status: !payload.ok && payload.errors ? 400 : 200,
    headers: JSON_HEADERS,
  });
}
