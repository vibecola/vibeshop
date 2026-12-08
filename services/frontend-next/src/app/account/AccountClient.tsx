"use client";

import { useState } from "react";

import { Section, SectionHead } from "@/components/cabinet/sections";
import { useDeleteAccount } from "@/components/account/useDeleteAccount";
import type { EmailStatus } from "@/lib/session";

import { InstallSheet } from "@/components/pwa-install/InstallSheet";

import { EmailSheet } from "./EmailSheet";
import { InstallSection } from "./InstallSection";
import { NotificationsCard } from "./NotificationsCard";
import { type NotificationMatrix, useNotificationMatrix } from "./notification-matrix";
import { PasswordSheet } from "./PasswordSheet";
import { RowDivider, RowNote, RowValue, Rows, SettingRow } from "./rows";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Содержимое страницы /account — порт account.html и account.js.
 *
 * Скелетона нет, и это первое отличие от оригинала. Там страница приезжала
 * пустой, ждала ответа `/api/users/me` в auth-guard.js и только по событию
 * `user-loaded` показывала содержимое, то есть каждый заход начинался с трёх
 * серых прямоугольников. Здесь и почта, и логин, и настройка писем известны на
 * сервере: первый кадр уже настоящий.
 *
 * Второе отличие — плотность. Пять карточек стали тремя: вход, письма,
 * удаление. Почта, логин и пароль — это не пять отдельных тем, а один вопрос
 * «как я сюда попадаю», и каждой из них хватает строки. На телефоне страница
 * помещается на экран, тогда как пять карточек с 40-пиксельными значками и
 * серыми полями значений занимали два с половиной.
 *
 * Шапки страницы сверху на телефоне нет: её не рисует `CabinetChrome` там, где
 * есть нижняя панель. Возвращать её сюда, как это сделано на `/profile`,
 * незачем — там полоса нужна, чтобы было написано, чья это компания, а
 * аккаунт принадлежит человеку, и логотип компании над ним ничего не
 * объясняет.
 */

type Props = {
  initialEmail: string | null;
  /**
   * Известна ли почта. `unknown` — api-server не ответил, и пустое поле здесь
   * значит «спросить не у кого», а не «почта не привязана». Показать в этот
   * момент янтарное «укажите почту» значило бы соврать человеку, у которого
   * она давно привязана.
   */
  initialStatus: EmailStatus;
  username: string | null;
  /** Кабинет компании: заглушки «Скоро» и предупреждение о заказах при удалении. */
  isCompany: boolean;
  /** Письма и уведомления — компании и специалисту; админу их слать некуда. */
  showNotifications: boolean;
  /** Матрица уведомлений; `null` — прочитать не удалось. */
  notifications: NotificationMatrix | null;
};

export function AccountClient({
  initialEmail,
  initialStatus,
  username,
  isCompany,
  showNotifications,
  notifications,
}: Props) {
  const matrix = useNotificationMatrix(notifications);
  // Почта живёт здесь, а не в шторке: от неё зависят и строка почты, и
  // доступность писем, и привязать её можно не перезагружая страницу.
  const [email, setEmail] = useState(initialEmail);
  const [known, setKnown] = useState(initialStatus !== "unknown");
  const [emailOpen, setEmailOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [installOpen, setInstallOpen] = useState(false);
  const { deleteAccount, deleting, busy } = useDeleteAccount({ company: isCompany });

  const hasEmail = Boolean(email);
  const missing = known && !hasEmail;

  return (
    <PageColumn width="narrow">
      <header className="px-0.5 pb-1 md:pb-0">
        <h1 className="text-[26px] font-bold leading-tight tracking-[-0.02em] text-neutral-text md:text-4xl">
          Аккаунт
        </h1>
        <p className="mt-1 text-[13px] text-neutral-text-secondary md:text-sm">
          Данные для входа и безопасность
        </p>
      </header>

      <Section>
        <SectionHead icon="lock" title="Вход" sub="Почта, логин и пароль" />

        <Rows>
          <SettingRow
            label="Почта"
            onClick={() => setEmailOpen(true)}
            value={
              hasEmail ? (
                <span className="flex min-w-0 items-center gap-1.5">
                  <span className="material-symbols-outlined shrink-0 text-base text-emerald-500">
                    check_circle
                  </span>
                  <RowValue tone="ink">{email}</RowValue>
                </span>
              ) : missing ? (
                <span className="shrink-0 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-bold text-amber-700">
                  Не указана
                </span>
              ) : (
                <RowValue>—</RowValue>
              )
            }
          />

          {missing ? (
            <RowNote>Укажите почту, чтобы вернуть доступ, если забудете пароль.</RowNote>
          ) : null}

          {/* Логин показываем только тем, у кого он есть: регистрация по почте
              логина не заводит, и пустая строка «Логин: —» объясняла бы
              человеку способ входа, которого у него нет. Строка не нажимается:
              логин не меняется, это справка, а не действие. */}
          {username ? (
            <>
              <RowDivider />
              <SettingRow
                label="Логин"
                hint="Постепенно заменяем входом по почте"
                value={<RowValue tone="ink">{username}</RowValue>}
              />
            </>
          ) : null}

          <RowDivider />
          <SettingRow
            label="Пароль"
            onClick={() => setPasswordOpen(true)}
            value={
              <span className="text-[15px] tracking-[0.15em] text-neutral-text-secondary">
                ••••••••
              </span>
            }
          />
        </Rows>
      </Section>

      {showNotifications ? (
        <NotificationsCard matrix={matrix} hasEmail={hasEmail} onInstallHelp={() => setInstallOpen(true)} />
      ) : null}

      <InstallSection onOpen={() => setInstallOpen(true)} />

      {/* Удаление стоит тихой строкой внизу, а не красной карточкой вровень с
          остальными. Найти его должно быть легко, кричать оно не должно:
          красный значок и красная подпись говорят достаточно, а рамка вокруг
          всей карточки ставила бы редкое необратимое действие на один вес с
          настройкой писем. */}
      <div>
        <Section>
          <Rows>
            <SettingRow
              icon="delete_forever"
              danger
              label={deleting ? "Удаляем…" : "Удалить аккаунт"}
              muted={busy}
              onClick={() => void deleteAccount()}
            />
          </Rows>
        </Section>
        <p className="mt-2 px-3 text-xs leading-snug text-gray-400">
          Профиль скроется сразу. Данные удалятся через 30 дней: до этого аккаунт можно вернуть.
          {isCompany ? " Незавершённые заказы отменятся, и восстановление их не вернёт." : null}
        </p>
      </div>

      <EmailSheet
        open={emailOpen}
        onClose={() => setEmailOpen(false)}
        email={email}
        onEmailChange={(value) => {
          setEmail(value);
          setKnown(true);
        }}
      />
      <PasswordSheet open={passwordOpen} onClose={() => setPasswordOpen(false)} />
      <InstallSheet
        open={installOpen}
        onClose={() => setInstallOpen(false)}
        company={showNotifications}
      />
    </PageColumn>
  );
}
