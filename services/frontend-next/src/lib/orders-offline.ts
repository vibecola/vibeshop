import { OFFLINE_DB, OFFLINE_SHELL_CACHE, UNREACHABLE_MARK } from "./offline-pages";
import type { OrderDetail, OrderListItem, OrdersStats } from "./orders";
import type { StoredDetailMeta } from "./orders-offline-plan";

/**
 * Копия заказов на телефоне (NEC-457): список, карточки и их владелец.
 *
 * IndexedDB, а не localStorage: сто карточек с историей не влезают в его пять
 * мегабайт, а запись туда синхронная. Каждая операция открывает базу и
 * закрывает её за собой: иначе `clearOfflineData` в соседней вкладке ждал бы
 * закрытия соединения, которого нет.
 *
 * Все функции переживают отсутствие хранилища молча: копия это удобство, и
 * ломать ради неё экран нельзя.
 */

export type OfflineOwner = { userId: number; companyId: number | null };

export type OfflineList = {
  items: OrderListItem[];
  stats: OrdersStats | null;
  fingerprint: string;
  syncedAt: number;
};

type DetailRow = StoredDetailMeta & { detail: OrderDetail };

const DB_VERSION = 1;
const STORES = ["meta", "details"] as const;

function openDb(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === "undefined") return Promise.resolve(null);
  return new Promise((resolve) => {
    let request: IDBOpenDBRequest;
    try {
      request = indexedDB.open(OFFLINE_DB, DB_VERSION);
    } catch {
      resolve(null);
      return;
    }
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains("meta")) db.createObjectStore("meta");
      if (!db.objectStoreNames.contains("details")) db.createObjectStore("details", { keyPath: "id" });
    };
    request.onsuccess = () => {
      const db = request.result;
      // База той же версии без хранилищ получается, если её открыли без
      // версии чем-то посторонним. Работать с ней нечем, падать незачем.
      if (STORES.every((name) => db.objectStoreNames.contains(name))) {
        resolve(db);
      } else {
        db.close();
        resolve(null);
      }
    };
    request.onerror = () => resolve(null);
    request.onblocked = () => resolve(null);
  });
}

function settle<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function withStores<T>(
  mode: IDBTransactionMode,
  run: (meta: IDBObjectStore, details: IDBObjectStore) => Promise<T>,
): Promise<T | null> {
  const db = await openDb();
  if (!db) return null;
  try {
    const tx = db.transaction([...STORES], mode);
    // Слушатели до первой операции: транзакция может завершиться раньше, чем
    // до них дойдёт очередь.
    const finished = new Promise<void>((resolve, reject) => {
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
    finished.catch(() => undefined);
    const result = await run(tx.objectStore("meta"), tx.objectStore("details"));
    await finished;
    return result;
  } catch {
    return null;
  } finally {
    db.close();
  }
}

/** Копия принадлежит этому человеку и компании; чужая стирается. */
export async function claimOwner(owner: OfflineOwner): Promise<void> {
  await withStores("readwrite", async (meta, details) => {
    const stored = (await settle(meta.get("owner"))) as OfflineOwner | undefined;
    if (stored && stored.userId === owner.userId && stored.companyId === owner.companyId) return;
    await settle(meta.clear());
    await settle(details.clear());
    await settle(meta.put(owner, "owner"));
  });
}

export async function readList(): Promise<OfflineList | null> {
  const list = await withStores("readonly", async (meta) => (await settle(meta.get("list"))) as OfflineList | undefined);
  return list ?? null;
}

export async function saveList(list: OfflineList): Promise<void> {
  await withStores("readwrite", async (meta) => {
    await settle(meta.put(list, "list"));
  });
}

export async function readDetail(id: number): Promise<OrderDetail | null> {
  const row = await withStores("readonly", async (_meta, details) => (await settle(details.get(id))) as DetailRow | undefined);
  return row?.detail ?? null;
}

export async function readDetailMeta(): Promise<StoredDetailMeta[]> {
  const rows = await withStores("readonly", async (_meta, details) => (await settle(details.getAll())) as DetailRow[]);
  return (rows ?? []).map(({ id, key, savedAt, openedAt }) => ({ id, key, savedAt, openedAt }));
}

/** `opened` — карточку открыл человек: такие живут дольше неактивных. */
export async function saveDetail(detail: OrderDetail, key: string, opened: boolean): Promise<void> {
  const now = Date.now();
  await withStores("readwrite", async (_meta, details) => {
    const previous = (await settle(details.get(detail.id))) as DetailRow | undefined;
    const row: DetailRow = {
      id: detail.id,
      key,
      savedAt: now,
      openedAt: opened ? now : (previous?.openedAt ?? null),
      detail,
    };
    await settle(details.put(row));
  });
}

export async function deleteDetails(ids: number[]): Promise<void> {
  if (!ids.length) return;
  await withStores("readwrite", async (_meta, details) => {
    await Promise.all(ids.map((id) => settle(details.delete(id))));
  });
}

/** Когда сервер в последний раз не ответил, по отметке воркера или запуска. */
export async function readUnreachableMark(): Promise<number | null> {
  try {
    if (typeof caches === "undefined") return null;
    const hit = await caches.match(UNREACHABLE_MARK, { cacheName: OFFLINE_SHELL_CACHE });
    const at = hit ? Number(await hit.text()) : Number.NaN;
    return Number.isFinite(at) ? at : null;
  } catch {
    return null;
  }
}

/**
 * Попросить у браузера не стирать копию. Только в установленном приложении:
 * Safari стирает данные сайта, который не открывали семь дней, а в браузере
 * просьба без установки всё равно почти всегда получает отказ.
 */
export function requestPersistentStorage(): void {
  try {
    if (!document.documentElement.classList.contains("pwa-standalone")) return;
    void navigator.storage?.persist?.().catch(() => false);
  } catch {
    /* нет Storage API */
  }
}
