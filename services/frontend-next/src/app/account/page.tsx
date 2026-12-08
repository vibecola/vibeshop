import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { apiGetAuthed } from "@/lib/api";
import { requireAnyUser, type Company, type Specialist } from "@/lib/session";

import { AccountClient } from "./AccountClient";
import type { NotificationMatrix } from "./notification-matrix";

/**
 * `/account` — данные для входа и безопасность. Порт templates/account.html.
 *
 * Страница общая для обоих кабинетов, поэтому и гейт у неё общий:
 * `requireAnyUser`, а не `requireCompanyUser`. Онбординг здесь намеренно не
 * проверяется — в отличие от остальных страниц кабинета, куда auth-guard.js
 * гнал из мастера настройки. Аккаунт это единственное место, где можно сменить
 * пароль и удалить учётную запись, и запирать его за незаполненным профилем
 * компании значит запирать человека внутри мастера.
 *
 * Оболочка выбирается по роли: специалисту — меню эксперта, компании и админу —
 * меню компании. В Jinja обе версии лежали в одном шаблоне двумя скрытыми
 * блоками, и нужный показывал скрипт после ответа api-server.
 */

export const metadata: Metadata = {
  title: "Аккаунт",
  // Кабинет: nginx на этот путь X-Robots-Tag не ставит (его ставил middleware
  // FastAPI, до которого запрос больше не доходит), поэтому объявляем здесь.
  // Второй барьер — Disallow в robots.txt — остаётся на месте.
  robots: { index: false, follow: false },
};

// Страница персональная от первой до последней строки.
export const dynamic = "force-dynamic";

/** Матрица уведомлений аккаунта; `null` — прочитать не удалось, тумблеры не рисуются выдуманными. */
async function loadNotifications(): Promise<NotificationMatrix | null> {
  const result = await apiGetAuthed<NotificationMatrix>("/api/users/me/notification-settings");
  return result.status === "authenticated" ? result.data : null;
}

export default async function AccountPage() {
  const { user, emailStatus, offline } = await requireAnyUser("/account");

  if (user.user_type === "specialist") {
    const result = await apiGetAuthed<Specialist | { specialist: Specialist }>(
      "/api/specialists/me",
    );
    const raw = result.data;
    const notifications = await loadNotifications();
    const specialist =
      raw && typeof raw === "object" && "specialist" in raw
        ? (raw as { specialist: Specialist }).specialist
        : (raw as Specialist | null);

    return (
      <ExpertShell
        user={user}
        specialist={specialist}
        emailStatus={emailStatus}
        offline={offline}
        current="/account"
      >
        <AccountClient
          initialEmail={user.email}
          initialStatus={emailStatus}
          username={user.username ?? null}
          isCompany={false}
          showNotifications
          notifications={notifications}
        />
      </ExpertShell>
    );
  }

  const companyResult = await apiGetAuthed<Company>("/api/companies/me");
  const company = companyResult.data;

  // Настройку писем показываем только владельцу компании. У админа своей
  // компании нет, /api/companies/me ответит ему отказом — раздел просто не
  // рисуется, вместо приглушённой галочки, которую всё равно не сохранить.
  const showNotifications = user.user_type === "company";

  const notifications = showNotifications ? await loadNotifications() : null;

  return (
    <CabinetShell
      user={user}
      company={company}
      emailStatus={emailStatus}
      offline={offline}
      current="/account"
    >
      <AccountClient
        initialEmail={user.email}
        initialStatus={emailStatus}
        username={user.username ?? null}
        isCompany={showNotifications}
        showNotifications={showNotifications}
        notifications={notifications}
      />
    </CabinetShell>
  );
}
