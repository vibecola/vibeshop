import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { apiGetAuthed } from "@/lib/api";
import { homePathFor } from "@/lib/home-path";
import { PWA_WELCOME_COOKIE, PWA_WELCOME_PATH } from "@/lib/pwa-welcome";
import type { User } from "@/lib/session";

/**
 * Куда попадает установленное приложение сразу после заставки.
 *
 * Ярлык на домашнем экране открывает `/pwa/start.html` — прекешированный
 * документ заставки, — и тот, убедившись, что origin отвечает, уходит сюда.
 * Дальше решение принимает сервер: вошедшего ведём в его кабинет, гостя — на
 * главную. Раньше запуск всегда открывал главную, и человек с живой сессией
 * каждый раз начинал день с нажатия «Войти» на странице, где ему нечего
 * делать.
 *
 * Экрана у страницы нет намеренно. Любая разметка здесь — это лишний кадр
 * между заставкой и кабинетом: браузер держит на экране предыдущий документ,
 * пока следующий не отрисован, и заставка сменяется сразу целевым экраном.
 *
 * Три состояния, и различать их обязательно:
 *
 * - кука access жива → кабинет по типу аккаунта;
 * - куки нет или она истекла → это НЕ обязательно гость. Access живёт час, а
 *   приложение открывают раз в день, так что для вошедшего человека истёкшая
 *   кука — обычное состояние запуска. Обновить её здесь невозможно: refresh
 *   лежит на пути `/api/auth` и до Next не доезжает. Поэтому уходим на
 *   `/api/auth/web-session` — он и ротацию сделает, и вернёт обратно, а
 *   гостя, у которого сессии нет вовсе, отправит по `anon` на главную;
 * - api-server молчит → главная. Публичная половина рисуется и без него, а
 *   увести человека на вход из-за чужого таймаута значило бы соврать, что
 *   сессия кончилась.
 *
 * Самый первый запуск на устройстве — четвёртое состояние поверх этих трёх.
 * Пока куки `pwa_welcome_seen` нет, вошедший и гость попадают не в кабинет и
 * не на главную, а на вступление `/pwa/welcome` (`lib/pwa-welcome.ts`), и уже
 * оно, дочитанное или пропущенное, ставит куку и уводит туда, куда увёл бы
 * запуск. Гость идёт туда через `anon`: web-session возвращает его сюда
 * только с живой сессией, а без неё сразу на адрес из `anon`. Молчание
 * api-server вступления не получает: кто пришёл, неизвестно, и показать ему
 * чужой набор страниц хуже, чем показать главную.
 */

export const dynamic = "force-dynamic";

export default async function PwaLaunchPage({
  searchParams,
}: {
  searchParams: Promise<{ r?: string }>;
}) {
  const { r } = await searchParams;
  const auth = await apiGetAuthed<User>("/api/users/me");
  const firstLaunch = !(await cookies()).has(PWA_WELCOME_COOKIE);

  if (auth.status === "authenticated") {
    // Удалённый аккаунт узнаёт об этом на своём экране, а не на входе:
    // гейты кабинета уводят туда же.
    if (auth.data.deleted_at) redirect("/account-disabled");
    if (firstLaunch) redirect(PWA_WELCOME_PATH);
    redirect(homePathFor(auth.data.user_type));
  }

  // `not_found` — сессия ссылается на удалённого пользователя: обновлять
  // нечего, но и вход предлагать незачем.
  if (auth.status === "unavailable" || auth.status === "not_found") redirect("/");

  // Круг возможен только при сломанной выдаче токенов: web-session положил
  // свежую куку, а /api/users/me всё равно отвечает 401. Признаваться в этом
  // главной страницей лучше, чем гонять запуск по кольцу.
  if (r === "1") redirect("/");

  const next = encodeURIComponent("/pwa/launch?r=1");
  const anon = encodeURIComponent(firstLaunch ? PWA_WELCOME_PATH : "/");
  redirect(`/api/auth/web-session?next=${next}&anon=${anon}`);
}
