import type { Metadata } from "next";

import { AuthCard } from "@/components/site/AuthCard";
import { AuthShell } from "@/components/site/AuthShell";

import { RecoverPasswordClient } from "./RecoverPasswordClient";

/**
 * Смена пароля по ссылке из письма — порт
 * services/frontend/templates/recover-password.html и static/js/recover-password.js.
 *
 * Токен сервер не проверяет и проверить не может: ручки «жив ли токен» у
 * api-server нет, есть только `POST /api/auth/reset-password`, которая его
 * тратит. Поэтому страница рисует форму сразу, а негодную ссылку показывает
 * ответом на отправку — ровно как оригинал. Заводить ради первого кадра
 * проверяющую ручку значило бы дать перебор токенов без всякой платы.
 *
 * Закрыта от индексации трижды: Disallow `/recover-password/` в robots.txt
 * (`lib/public-pages.ts`), X-Robots-Tag из next.config.ts и мета ниже.
 */

export const metadata: Metadata = {
  title: { absolute: "Смена пароля — Благоустрой" },
  robots: { index: false, follow: false },
};

export default async function RecoverPasswordPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;

  return (
    <AuthShell>
      <AuthCard
        icon="lock_reset"
        title="Смена пароля"
        lead="Задайте новый пароль. Ссылка действительна один раз."
      >
        <RecoverPasswordClient token={token} />
      </AuthCard>
    </AuthShell>
  );
}
