import * as Sentry from "@sentry/nextjs";

/** Пауза перед прогревом: сервер успевает поднять слушатель порта. */
const WARMUP_DELAY_MS = 5_000;

/**
 * Прогрев `sitemap.xml` после старта: холодная сборка карты — сотня с лишним
 * запросов к поиску, и первый после выката запрос краулера упирался в таймаут
 * nginx (504, декабрь 2026). Запрос к себе, а не вызов `lib/sitemap.ts`
 * напрямую: instrumentation и роуты Next собирает в разные бандлы, и кэш
 * модуля, прогретый отсюда, роуту мог бы не достаться.
 *
 * Не во время `next build` (там нет ни сервера, ни поиска) и не в деве, где
 * сервер перезапускается на каждую правку. Ошибка прогрева ничего не ломает:
 * карту соберёт первый настоящий запрос.
 */
function warmSitemap() {
  if (process.env.NEXT_PHASE === "phase-production-build") return;
  if (process.env.NODE_ENV !== "production") return;
  const port = process.env.PORT || "3000";
  setTimeout(() => {
    fetch(`http://127.0.0.1:${port}/sitemap.xml`, { signal: AbortSignal.timeout(120_000) })
      .then((response) => response.body?.cancel())
      .catch(() => undefined);
  }, WARMUP_DELAY_MS).unref?.();
}

export async function register() {
  if (process.env.NEXT_RUNTIME === "nodejs") {
    await import("./sentry.server.config");
    warmSitemap();
  }

  if (process.env.NEXT_RUNTIME === "edge") {
    await import("./sentry.edge.config");
  }
}

export const onRequestError = Sentry.captureRequestError;
