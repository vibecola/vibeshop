import { llmsText } from "@/lib/llms";

/**
 * llms.txt — краткое описание сервиса для языковых моделей.
 *
 * Порт services/frontend/routers/seo.py. Файл отдаётся приложением, а не
 * статикой, ровно по той же причине: адрес сайта берётся из окружения, и
 * дубликат в static/ пришлось бы править руками при каждой смене домена.
 *
 * Текст собирается в `lib/llms.ts` из списка функций приложения
 * (`content/app-features.ts`), а не пишется здесь: так он не отстаёт от главной.
 */
export const dynamic = "force-static";

export function GET() {
  return new Response(llmsText(), {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=3600",
    },
  });
}
