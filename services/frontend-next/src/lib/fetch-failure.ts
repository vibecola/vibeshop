/**
 * Почему запрос к api-server не удался — текстом для ошибки страницы.
 *
 * Без этого в GlitchTip видно только «не отдал товар 34285», и таймаут не
 * отличить от 429 и от лежащего api-server. Строки нарочно стабильные: по
 * ним фильтр в `lib/sentry-config.ts` узнаёт перезапуск api-server на выкате.
 *
 * undici на любую сетевую неудачу отвечает одним «fetch failed», а что
 * случилось, лежит в `cause.code`. Без кода отказ в соединении (перезапуск)
 * не отличить от сброса под нагрузкой — и фильтр глушил бы оба.
 */
export function failureReason(error: unknown, timeoutMs: number): string {
  if (error instanceof Error) {
    if (error.name === "TimeoutError") return `таймаут ${timeoutMs} мс`;
    const code = (error as { cause?: { code?: unknown } }).cause?.code;
    return typeof code === "string" ? `${error.message} (${code})` : error.message;
  }
  return String(error);
}
