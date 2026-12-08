import { JSON_HEADERS, calculatorsIndex } from "@/lib/calculator-agent";

/** Список калькуляторов с параметрами и примерами — точка входа для агента. */
export const dynamic = "force-static";

export function GET() {
  return new Response(JSON.stringify(calculatorsIndex(), null, 2), { headers: JSON_HEADERS });
}
