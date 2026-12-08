import type { Metadata } from "next";

import { AuthCard } from "@/components/site/AuthCard";
import { AuthShell } from "@/components/site/AuthShell";
import { capEndpoint } from "@/lib/cap.server";
import { assetQuery } from "@/lib/env";

import { ForgotPasswordClient } from "./ForgotPasswordClient";

/**
 * Запрос ссылки для смены пароля — порт
 * services/frontend/templates/forgot-password.html и static/js/forgot-password.js.
 *
 * Сервер здесь решает ровно два вопроса: адрес капчи (он приезжает из секрета
 * и в статику не впекается) и рамка страницы. Всё остальное — состояние формы
 * в ForgotPasswordClient.
 *
 * Страница закрыта от индексации трижды, как и `/login`: Disallow в robots.txt
 * (список в `lib/public-pages.ts`), заголовок X-Robots-Tag из next.config.ts и
 * мета ниже. На половине FastAPI то же самое делал middleware `mark_noindex`,
 * до которого запрос сюда не доходит.
 */

export const metadata: Metadata = {
  title: { absolute: "Восстановление пароля — Благоустрой" },
  robots: { index: false, follow: false },
};

// Капча приезжает из секрета, который в статику впекать нельзя.
export const dynamic = "force-dynamic";

export default function ForgotPasswordPage() {
  const v = assetQuery();
  const cap = capEndpoint();

  return (
    <>
      <AuthShell>
        <AuthCard
          icon="lock_reset"
          title="Восстановление пароля"
          lead="Введите почту, указанную при регистрации. Мы отправим ссылку для смены пароля."
        >
          <ForgotPasswordClient capEndpoint={cap} />
        </AuthCard>
      </AuthShell>

      {cap ? <script src={`/static/js/cap-widget.js${v}`} /> : null}
    </>
  );
}
