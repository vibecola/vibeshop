/**
 * Что редакция умеет со своим роликом сверх кабинета — порт той части
 * admin_static/js/admin-videos.js, которой в кабинете нет.
 *
 * Сам экран общий: `/admin/videos` показывает те же плитки, ту же загрузку и
 * тот же плеер, что `/videos` и `/expert/videos`, и берёт список тем же ключом
 * `/api/search/key/video-author`. У админа `resolve_author` отвечает парой
 * («admin», id пользователя), так что раздел показывает ролики самой редакции.
 * Различия приезжают областью `ADMIN_VIDEOS_SCOPE`, а сюда — два запроса,
 * которых у кабинета быть не может.
 *
 * Оба идут в АДМИНСКИЕ пути `/api/video-posts/{id}/*`, а не в авторские
 * `/me/{id}`: те проверяют владение, эти проверяют роль. Путать их нельзя,
 * хотя на этом экране они ведут к одной и той же записи.
 */

import { apiFetch } from "./auth-client";
import { errorText, NO_CONNECTION } from "./videos";
import type { TargetType } from "@/components/ui/TransferPicker";

const API = "/api/video-posts";

/**
 * Выпустить свой ролик в ленту.
 *
 * Флага два и ставятся они разными ручками. `is_verified` — решение модератора
 * (`PATCH /{id}/verify`, только админ), `is_active` — выключатель автора
 * (`PATCH /me/{id}`). Одобренный ролик со снятым `is_active` в ленту всё равно
 * не попадёт, поэтому второй запрос уходит следом, но только если показ и
 * правда выключен: лишний PATCH ради значения, которое уже стоит, — это лишний
 * повод для отказа.
 *
 * Порядок именно такой. Если первый запрос прошёл, а второй нет, ролик остаётся
 * одобренным и скрытым — состояние честное, о нём и сообщает ошибка. Обратный
 * порядок дал бы видимый, но не одобренный ролик, то есть ничего.
 */
export async function publishVideo(
  id: number,
  options: { activate: boolean },
): Promise<void> {
  const verified = await apiFetch(`${API}/${id}/verify`, {
    method: "PATCH",
    body: { is_verified: true },
  });
  if (!verified) throw new Error(NO_CONNECTION);
  if (!verified.ok) throw new Error(await errorText(verified, "Не удалось опубликовать ролик"));

  if (!options.activate) return;

  const shown = await apiFetch(`${API}/me/${id}`, {
    method: "PATCH",
    body: { is_active: true },
  });
  if (!shown || !shown.ok) {
    throw new Error("Ролик одобрен, но включить показ не удалось. Попробуйте ещё раз.");
  }
}

/**
 * Передать ролик специалисту или компании.
 *
 * Владение роликом — это пара (author_type, author_id), и по ней же выдаётся
 * ключ поиска «мои ролики». Поэтому после передачи ролик исчезает из раздела
 * редакции и появляется в кабинете получателя, а файлы в хранилище остаются на
 * своих местах. Тип получателя обязателен: id специалистов и компаний идут из
 * разных последовательностей, и одно число без типа адресовало бы двоих сразу.
 */
export async function transferVideo(
  id: number,
  authorType: TargetType,
  authorId: number,
): Promise<void> {
  const res = await apiFetch(`${API}/${id}/transfer`, {
    method: "POST",
    body: { author_type: authorType, author_id: authorId },
  });
  if (!res) throw new Error(NO_CONNECTION);
  if (!res.ok) throw new Error(await errorText(res, "Не удалось передать ролик"));
}
