import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { apiGetAuthed } from "@/lib/api";
import { homePathFor } from "@/lib/home-path";
import { welcomeAudienceFor, welcomePagesFor } from "@/lib/pwa-welcome";
import { unwrapSpecialist, type SpecialistAnswer, type User } from "@/lib/session";

import { WelcomeClient } from "./WelcomeClient";

/**
 * Вступление при первом запуске установленного приложения.
 *
 * Сюда уводит `/pwa/launch`, пока на устройстве нет куки «показано»
 * (`lib/pwa-welcome.ts`). Страница сама спрашивает, кто пришёл, а не получает
 * это параметром: запуск уже привёл куку в порядок, второй вопрос к api-server
 * стоит один поход, а роль в адресе означала бы, что страница верит адресу
 * больше, чем куке.
 *
 * Гейта из `session.ts` здесь нет намеренно. Гейты требуют вошедшего и уводят
 * гостя на вход, а вступление читает и гость: на iPhone установленное
 * приложение не видит куки браузера, и первый запуск там всегда без сессии.
 * Гость получает полный набор страниц и кнопку «Войти» вместо «Начать».
 *
 * Молчание api-server (`unavailable`) считается за гостя. Сюда с таким
 * ответом запуск не уводит, значит это либо прямой заход по адресу, либо
 * сервер лёг между двумя запросами; в обоих случаях полный набор и «Войти»
 * лучше пустого экрана.
 *
 * Роль специалиста спрашивается ради мастера: у него нет ни статей, ни
 * аналитики, и рассказывать о них значило бы обещать разделы, которых в его
 * меню нет. Разбор ответа ручки общий с гейтом (`unwrapSpecialist`).
 */

export const metadata: Metadata = {
  title: "Добро пожаловать",
  robots: { index: false, follow: false },
};

// Страница персональная и вся зависит от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function PwaWelcomePage() {
  const auth = await apiGetAuthed<User>("/api/users/me");

  if (auth.status !== "authenticated") {
    return (
      <WelcomeClient pages={welcomePagesFor("everyone")} next="/login" finishLabel="Войти" />
    );
  }

  // Удалённый аккаунт узнаёт об этом на своём экране: туда же уводят и гейты
  // кабинета, и сам запуск.
  if (auth.data.deleted_at) redirect("/account-disabled");

  let specialistRole: string | null = null;
  if (auth.data.user_type === "specialist") {
    const card = await apiGetAuthed<SpecialistAnswer>("/api/specialists/me");
    specialistRole = unwrapSpecialist(card.data)?.role ?? null;
  }

  const audience = welcomeAudienceFor(auth.data.user_type, specialistRole);

  return (
    <WelcomeClient
      pages={welcomePagesFor(audience)}
      next={homePathFor(auth.data.user_type)}
      finishLabel="Начать"
    />
  );
}
