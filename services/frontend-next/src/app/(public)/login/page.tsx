import type { Metadata } from "next";

import { AuthShell } from "@/components/site/AuthShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { capEndpoint } from "@/lib/cap.server";
import { assetQuery } from "@/lib/env";

import { LoginClient } from "./LoginClient";

/**
 * Вход и регистрация — порт services/frontend/templates/login.html.
 *
 * Серверная часть здесь ровно та, что не может быть клиентской: адрес капчи
 * (он приезжает из секрета) и обёртка страницы. Всё поведение — вкладки,
 * отправка форм, подтверждение почты кодом, разбор `?next=` и `?tab=register` —
 * в LoginClient, обычным React-состоянием.
 *
 * Фон, логотип и колонка — общие с восстановлением пароля (`AuthShell`).
 *
 * Страница закрыта от индексации: в robots.txt `/login` стоит в Disallow, а
 * заголовок X-Robots-Tag добавляет next.config.ts. Мета ниже — третий барьер,
 * тот самый, что раньше ставил base.html по умолчанию для всего непубличного.
 */

export const metadata: Metadata = {
  title: { absolute: "Вход в кабинет — Благоустрой" },
  robots: { index: false, follow: false },
};

// Капча приезжает из секрета, который в статику впекать нельзя.
export const dynamic = "force-dynamic";

export default function LoginPage() {
  const v = assetQuery();
  const cap = capEndpoint();

  return (
    <>
      <AuthShell>
        {/* Провайдеры ради подтверждения «Убрать с устройства» у запомненных
            аккаунтов: без них вопрос отвечает «нет», и крестик молчит. */}
        <UiProviders>
          <LoginClient capEndpoint={cap} />
        </UiProviders>
      </AuthShell>

      {/* Сторонняя библиотека Cap: регистрирует кастомный элемент <cap-widget>.
          Переписывать её не на что, поэтому она осталась внешним файлом —
          единственный скрипт, который эта страница ещё грузит. */}
      {cap ? <script src={`/static/js/cap-widget.js${v}`} /> : null}
    </>
  );
}
