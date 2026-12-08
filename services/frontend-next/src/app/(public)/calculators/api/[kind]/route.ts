import { parseCalculatorQuery, resolveCalculatorKind } from "@/lib/calculators";
import { JSON_HEADERS, calculatorPayload, calculatorsIndex } from "@/lib/calculator-agent";

/**
 * JSON-калькулятор для ИИ-агентов: `/calculators/api/wallpaper?length=4&…`.
 *
 * Параметры те же, что у страницы `/calculators/<вид>`; описание —
 * `/calculators/openapi.json`. Нечитаемый параметр — 400 с объяснением, нехватка
 * данных — 200 с `ok: false` и списком параметров: агент поправит запрос сам.
 */
export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ kind: string }> }) {
  const { kind: requested } = await params;
  // `laminate`, `oboi` и подобное — тот же калькулятор, что `floor`, `wallpaper`.
  const kind = resolveCalculatorKind(requested);
  if (kind == null) {
    return new Response(
      JSON.stringify({ ok: false, message: `Нет калькулятора «${requested}». Есть: wallpaper, tile, floor, paint.`, ...calculatorsIndex() }),
      { status: 404, headers: JSON_HEADERS },
    );
  }
  const query = Object.fromEntries(new URL(request.url).searchParams);
  const payload = calculatorPayload(parseCalculatorQuery(kind, query));
  return new Response(JSON.stringify(payload, null, 2), {
    status: !payload.ok && payload.errors ? 400 : 200,
    headers: JSON_HEADERS,
  });
}
