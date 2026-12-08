import { OFFLINE_DB, OFFLINE_SHELL_CACHE, OFFLINE_THUMBS_CACHE } from "./offline-pages";

/**
 * Стереть копию заказов с телефона.
 *
 * В ней имена, телефоны и адреса покупателей, и после выхода или входа под
 * другим аккаунтом она оставаться не должна. Кэш чанков не трогаем: там код
 * сайта, общий для всех, и стирать его значит только заставить качать заново.
 *
 * Молча переживает отсутствие хранилищ: приватный режим, старый браузер.
 */
export async function clearOfflineData(): Promise<void> {
  await Promise.all([dropDatabase(), dropCaches()]);
}

function dropDatabase(): Promise<void> {
  return new Promise((resolve) => {
    try {
      if (typeof indexedDB === "undefined") return resolve();
      const request = indexedDB.deleteDatabase(OFFLINE_DB);
      // `blocked` значит «открыта в другой вкладке». Удаление всё равно
      // случится, когда та закроет соединение, а ждать его здесь незачем.
      request.onsuccess = () => resolve();
      request.onerror = () => resolve();
      request.onblocked = () => resolve();
    } catch {
      resolve();
    }
  });
}

async function dropCaches(): Promise<void> {
  try {
    if (typeof caches === "undefined") return;
    await Promise.all([caches.delete(OFFLINE_SHELL_CACHE), caches.delete(OFFLINE_THUMBS_CACHE)]);
  } catch {
    /* хранилище недоступно: стирать нечего */
  }
}
