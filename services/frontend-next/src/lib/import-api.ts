/**
 * Как раздел импорта разговаривает с сервером: одна ошибка и одно чтение
 * причины на все его модули.
 *
 * Раздел разложен по сущностям — `catalog-import.ts` про ЗАДАЧУ,
 * `catalog-feeds.ts` про ИСТОЧНИК, `category-mappings.ts` про СОПОСТАВЛЕНИЕ, —
 * но сервер у них один, и форма отказа у него одна: FastAPI кладёт причину в
 * `detail`. Это решение про сервер, а не про экран, поэтому живёт отдельно:
 * три копии разъехались бы на первой же правке формата ответа, и один экран
 * начал бы показывать «Не удалось» там, где соседний показывает причину.
 */

export class ImportApiError extends Error {
  /** Код ответа. `undefined` — до сервера не дошли вовсе. */
  status: number | undefined;

  constructor(message: string, status?: number) {
    super(message);
    this.name = "ImportApiError";
    this.status = status;
  }
}

/**
 * Причина отказа словами сервера, а если её нет — запасная своими.
 *
 * Запасную даёт вызывающий: «Не удалось получить источники» и «Не удалось
 * сохранить сопоставление» — разные предложения, и общее «Ошибка запроса»
 * вместо них не сказало бы человеку ничего.
 */
export async function apiDetail(response: Response, fallback: string): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  const text = body?.detail;
  return typeof text === "string" && text.trim() ? text : fallback;
}
