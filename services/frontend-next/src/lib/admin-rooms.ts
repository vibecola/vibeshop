/**
 * Комнаты — типы и ручки справочника, общие для `/admin/rooms` и
 * `/admin/room-categories`.
 *
 * Комната это раздел витрины («Кухня», «Ванная»), к которому привязаны
 * категории каталога. Список комнат нужен обоим экранам, и запись у них одна и
 * та же, поэтому тип и адреса лежат здесь, а не в двух копиях: `admin-room-
 * categories.ts` берёт отсюда `fetchRooms` и `Room`.
 *
 * **`GET /api/rooms/` уже отдаёт категории каждой комнаты.** Экран привязки в
 * оригинале спрашивал список, а потом ещё по запросу на комнату ради того же
 * поля: `get_all_with_categories` собирает их одним `json_agg`. Двадцать комнат
 * — двадцать лишних запросов на каждое открытие страницы.
 *
 * Пределы: название комнаты 1..255 (`RoomBase`), снимок до 10 МБ и только
 * PNG, JPEG, GIF, WEBP (`_ALLOWED_IMAGE_TYPES` в `services/rooms.py`).
 *
 * Клиентский модуль.
 */

import { apiFetch, errorFrom } from "./auth-client";

/**
 * Категория внутри комнаты — то, что кладёт в ответ `get_all_with_categories`.
 *
 * Осторожно с `sort_order`: это порядок категории **в каталоге**
 * (`categories.sort_order`), а не её приоритет в комнате. Приоритет в комнате
 * живёт в `room_categories.sort_order`, в ответе его нет, и виден он только
 * порядком элементов массива: запрос сортирует их `ORDER BY rc.sort_order,
 * c.name`. Поэтому очередь категорий здесь считается позицией в массиве, а не
 * этим полем.
 */
export type RoomCategory = {
  id: number;
  name: string;
  parent_id: number | null;
  sort_order: number;
  icon: string | null;
};

export type Room = {
  id: number;
  name: string;
  sort_order: number;
  image_url: string | null;
  thumbnail_url: string | null;
  categories: RoomCategory[];
};

export const ROOM_NAME_MAX = 255;
export const ROOM_IMAGE_MAX_BYTES = 10 * 1024 * 1024;
export const ROOM_IMAGE_TYPES = ["image/png", "image/jpeg", "image/jpg", "image/gif", "image/webp"];

export async function fetchRooms(): Promise<Room[]> {
  const res = await apiFetch("/api/rooms/");
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось загрузить комнаты."));
  const data = (await res.json()) as Room[] | null;
  return (Array.isArray(data) ? data : []).map((room) => ({
    ...room,
    categories: room.categories ?? [],
  }));
}

export async function createRoom(name: string, sortOrder: number): Promise<Room> {
  const res = await apiFetch("/api/rooms/", {
    method: "POST",
    body: { name, sort_order: sortOrder },
  });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось создать комнату."));
  return (await res.json()) as Room;
}

export async function renameRoom(id: number, name: string): Promise<Room> {
  const res = await apiFetch(`/api/rooms/${id}`, { method: "PATCH", body: { name } });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось сохранить комнату."));
  return (await res.json()) as Room;
}

export async function deleteRoom(id: number): Promise<void> {
  const res = await apiFetch(`/api/rooms/${id}`, { method: "DELETE" });
  if (!res || !(res.ok || res.status === 204)) {
    throw new Error(await errorFrom(res, "Не удалось удалить комнату."));
  }
}

export async function reorderRooms(orderedIds: number[]): Promise<void> {
  const res = await apiFetch("/api/rooms/reorder", {
    method: "PATCH",
    body: orderedIds.map((id, index) => ({ id, sort_order: index })),
  });
  if (!res || !(res.ok || res.status === 204)) {
    throw new Error(await errorFrom(res, "Не удалось сохранить порядок комнат."));
  }
}

export async function uploadRoomImage(
  id: number,
  file: File,
): Promise<{ image_url: string; thumbnail_url: string }> {
  const form = new FormData();
  form.append("file", file);
  const res = await apiFetch(`/api/rooms/${id}/image`, { method: "POST", formData: form });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось загрузить снимок."));
  return (await res.json()) as { image_url: string; thumbnail_url: string };
}

/** Адреса снимка, загруженного до сохранения: оригинал и превью. */
export interface RoomImageFile {
  image_url: string;
  thumbnail_url: string;
}

/**
 * Загрузить снимок комнаты сразу при выборе: файл уходит в бакет, а комната
 * не меняется. Ставит снимок в комнату `attachRoomImage` по «Сохранить» —
 * в том числе у новой, у которой id ещё нет.
 */
export async function uploadRoomImageFile(file: File): Promise<RoomImageFile> {
  const form = new FormData();
  form.append("file", file);
  const res = await apiFetch("/api/rooms/images/upload", { method: "POST", formData: form });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось загрузить снимок."));
  return (await res.json()) as RoomImageFile;
}

export async function attachRoomImage(id: number, image: RoomImageFile): Promise<RoomImageFile> {
  const res = await apiFetch(`/api/rooms/${id}/image`, { method: "PUT", body: image });
  if (!res || !res.ok) throw new Error(await errorFrom(res, "Не удалось поставить снимок."));
  return (await res.json()) as RoomImageFile;
}

export async function deleteRoomImage(id: number): Promise<void> {
  const res = await apiFetch(`/api/rooms/${id}/image`, { method: "DELETE" });
  if (!res || !(res.ok || res.status === 204)) {
    throw new Error(await errorFrom(res, "Не удалось убрать снимок."));
  }
}

/**
 * Проверка файла до отправки.
 *
 * Те же два условия, что у `upload_image`, но словами и до того, как десять
 * мегабайт уедут на сервер ради отказа.
 */
export function checkRoomImage(file: File): string | null {
  if (!ROOM_IMAGE_TYPES.includes(file.type)) {
    return "Снимок должен быть PNG, JPEG, GIF или WEBP.";
  }
  if (file.size > ROOM_IMAGE_MAX_BYTES) return "Снимок тяжелее 10 МБ сервер не примет.";
  return null;
}

export function validateRoomName(name: string): string | null {
  const trimmed = name.trim();
  if (!trimmed) return "Введите название комнаты.";
  if (trimmed.length > ROOM_NAME_MAX) {
    return `Название длиннее ${ROOM_NAME_MAX} символов сервер не примет.`;
  }
  return null;
}

/** Следующее место в конце списка: новая комната встаёт последней. */
export function nextSortOrder(rooms: Room[]): number {
  return rooms.length ? Math.max(...rooms.map((room) => room.sort_order ?? 0)) + 1 : 0;
}
