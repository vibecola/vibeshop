import { NextResponse } from "next/server";

import {
  PWA_WELCOME_COOKIE,
  PWA_WELCOME_COOKIE_MAX_AGE,
  safeWelcomeNext,
} from "@/lib/pwa-welcome";

/**
 * «Начать» и «Пропустить» на вступлении: запомнить, что показано, и увести.
 *
 * Куку ставит сервер, а не `document.cookie` на странице. Safari режет куки,
 * записанные скриптом, до семи дней, и вступление возвращалось бы каждую
 * неделю — а установленное приложение на iPhone это ровно Safari. Куке с
 * ответа сервера срок отдают целиком.
 *
 * Ответ — 303 с относительным `Location`. Абсолютный адрес пришлось бы
 * собирать из заголовков за nginx, и собранный по `http://` он отправил бы
 * человека на лишний круг через редирект на `https`. Относительный браузер
 * дополняет сам, тем origin, с которого пришёл запрос.
 *
 * `Secure` — по `X-Forwarded-Proto`: его ставит nginx на обоих контурах, а в
 * деве на `http://127.0.0.1:8002` кука без флага иначе не сохранилась бы вовсе.
 */

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const form = await request.formData();
  const next = safeWelcomeNext(form.get("next"));

  const response = new NextResponse(null, {
    status: 303,
    headers: { Location: next },
  });
  response.cookies.set({
    name: PWA_WELCOME_COOKIE,
    value: "1",
    maxAge: PWA_WELCOME_COOKIE_MAX_AGE,
    path: "/",
    sameSite: "lax",
    httpOnly: true,
    secure: request.headers.get("x-forwarded-proto") === "https",
  });
  return response;
}
