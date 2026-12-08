import { llmsFullText } from "@/lib/llms";

/**
 * llms-full.txt — подробное описание сервиса для языковых моделей: каждая
 * функция приложения с подробностями, ограничения и частые вопросы одним
 * файлом. Агенту не нужно обходить страницы, чтобы ответить «а умеет ли оно…».
 *
 * Собирается в `lib/llms.ts` из тех же строк, что главная. Индексируемость —
 * как у `llms.txt`: адрес перечислен в `INDEXABLE_EXACT` (`src/proxy.ts`).
 */
export const dynamic = "force-static";

export function GET() {
  return new Response(llmsFullText(), {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=3600",
    },
  });
}
