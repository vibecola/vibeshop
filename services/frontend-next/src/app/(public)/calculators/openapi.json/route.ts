import { JSON_HEADERS, calculatorsOpenApi } from "@/lib/calculator-agent";

/**
 * Описание калькуляторов в OpenAPI 3.1: по нему ассистенты с инструментами
 * (GPT Actions, MCP-обёртки над OpenAPI, LangChain) подключают расчёт сами.
 */
export const dynamic = "force-static";

export function GET() {
  return new Response(JSON.stringify(calculatorsOpenApi(), null, 2), { headers: JSON_HEADERS });
}
