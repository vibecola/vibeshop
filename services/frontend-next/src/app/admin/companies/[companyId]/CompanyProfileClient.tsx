"use client";

import { useState } from "react";

import { AccountSection } from "@/components/admin/AccountSection";
import { AdminPage } from "@/components/admin/AdminPage";
import { DangerZone, DeletedAccountNotice } from "@/components/admin/DangerZone";
import { Icon } from "@/components/icons";
import { ProfileSections } from "@/components/company-profile/ProfileSections";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { ProfileSkeleton, SaveBar } from "@/components/cabinet/SaveBar";
import { usePhone } from "@/components/cabinet/usePhone";
import { ToggleSection } from "@/components/company-profile/ui";
import { useCompanyProfile } from "@/components/company-profile/useCompanyProfile";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { deleteConfirmLabel, graceDaysLeft, ordersCancelWarning } from "@/lib/account-deletion";
import { apiFetch } from "@/lib/auth-client";
import { companyBase, errorFrom } from "@/lib/company-profile";

import { VerificationBadge } from "../CompaniesClient";
import Link from "next/link";

/**
 * Профиль компании глазами администратора — порт admin-company-profile.js.
 *
 * Сама форма общая с кабинетом (`src/components/company-profile/`): экран тот
 * же, и вторая его копия разъехалась бы с первой на первой же правке. Здесь
 * остаётся ровно то, чего компания про себя не решает: верификация, письма о
 * заказах, учётная запись и номер компании.
 */

export function CompanyProfileClient({
  companyId,
  siteOrigin,
}: {
  companyId: number;
  /** Публичный адрес сайта — из него собирается партнёрская ссылка компании. */
  siteOrigin: string;
}) {
  const toast = useToast();
  const confirm = useConfirm();
  // Письма о заказах правит только этот экран: в кабинете ими распоряжается
  // /account, и слать поле оттуда значило бы возвращать прочитанное значение.
  const profile = useCompanyProfile({ scope: companyId, orderEmails: true });
  const { company, form, state } = profile;
  const [verifying, setVerifying] = useState(false);
  const phone = usePhone();
  const [sectionsOpen, setSectionsOpen] = useState(false);

  async function toggleVerify() {
    if (!company) return;
    setVerifying(true);
    try {
      const next = !company.is_verified;
      const response = await apiFetch(
        `${companyBase(companyId)}/${next ? "verify" : "unverify"}`,
        { method: "POST", body: {} },
      );
      if (!response || !response.ok) {
        toast(await errorFrom(response, "Не удалось изменить статус"), "error");
        return;
      }
      profile.setCompany({ ...company, is_verified: next });
      toast(next ? "Компания верифицирована" : "Верификация снята", "success");
    } finally {
      setVerifying(false);
    }
  }

  const [deleting, setDeleting] = useState(false);

  /**
   * Удаление аккаунта компании — то же, что она делает сама на /account:
   * 30 дней на возврат, снятие с сайта и отмена незавершённых заказов. Число
   * заказов спрашиваем до вопроса и называем в нём, слова общие с /account.
   */
  async function removeCompany() {
    if (!company) return;
    const url = `/api/admin/companies/${companyId}/account`;
    setDeleting(true);
    let orders: number | null = null;
    try {
      const response = await apiFetch(url);
      if (response?.ok) orders = ((await response.json()) as { active_orders: number }).active_orders;
    } catch {
      // Число не узнали: окно всё равно скажет об отмене, только без числа.
    }
    setDeleting(false);

    const ok = await confirm({
      title: "Удалить аккаунт компании",
      message: `${ordersCancelWarning(orders)}Компания и её каталог будут скрыты с сайта. Аккаунт можно вернуть в течение 30 дней.`,
      confirmLabel: deleteConfirmLabel(orders),
      cancelLabel: "Отмена",
      danger: true,
      icon: "delete_forever",
    });
    if (!ok) return;

    setDeleting(true);
    try {
      const response = await apiFetch(url, { method: "DELETE" });
      if (!response || !response.ok) {
        toast(await errorFrom(response, "Не удалось удалить аккаунт компании"), "error");
        return;
      }
      const data = (await response.json().catch(() => null)) as { deleted_at?: string } | null;
      profile.setCompany({
        ...company,
        account_deleted_at: data?.deleted_at ?? new Date().toISOString(),
      });
      toast("Аккаунт компании удалён", "success");
    } finally {
      setDeleting(false);
    }
  }

  /**
   * Возврат аккаунта — та же ручка, что у админского восстановления любого
   * пользователя: она возвращает и контент, и файлы, и выдачу. Заказы, которые
   * удаление отменило, не возвращаются: об этом говорит подпись над кнопкой.
   */
  async function restoreCompany() {
    if (!company) return;
    setDeleting(true);
    try {
      const response = await apiFetch(`/api/users/${company.user_id}/restore`, {
        method: "POST",
        body: {},
      });
      if (!response || !response.ok) {
        toast(await errorFrom(response, "Не удалось восстановить аккаунт"), "error");
        return;
      }
      profile.setCompany({ ...company, account_deleted_at: null });
      toast("Аккаунт компании восстановлен", "success");
    } finally {
      setDeleting(false);
    }
  }

  const breadcrumbs = (
    // Уход с несохранёнными правками спрашивает `useUnsavedGuard` перехватом
    // клика, и ему всё равно, обычная это ссылка или next/link.
    <nav className="flex items-center gap-1.5 text-sm text-neutral-text-secondary">
      <Link prefetch={false} href="/admin/companies" className="transition-colors hover:text-primary">
        Компании
      </Link>
      <span className="material-symbols-outlined text-base">chevron_right</span>
      <span className="min-w-0 truncate font-medium text-neutral-text">
        {state === "loading" ? "Загрузка..." : (company?.name || "Без названия")}
      </span>
    </nav>
  );

  if (state === "error") {
    return (
      <AdminPage title="Профиль компании" breadcrumbs={breadcrumbs}>
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-5xl text-red-400">
            error_outline
          </span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text">Не удалось загрузить профиль</p>
            <p className="text-sm text-neutral-text-secondary">
              Компания не найдена или произошла ошибка.
            </p>
          </div>
          <Link prefetch={false}
            href="/admin/companies"
            className="flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            <span className="material-symbols-outlined text-lg">arrow_back</span>
            Вернуться к списку
          </Link>
        </div>
      </AdminPage>
    );
  }

  if (state === "loading" || !form || !company) {
    return (
      <AdminPage
        title="Профиль компании"
        description="Редактирование профиля компании"
        breadcrumbs={breadcrumbs}
      >
        <ProfileSkeleton />
      </AdminPage>
    );
  }

  // Разделы описаны один раз: на широком экране это ряд кнопок в шапке, на
  // телефоне — список в шторке, и набор у них обязан совпадать.
  const sections = [
    {
      href: `/admin/companies/${companyId}/analytics`,
      label: "Аналитика",
      icon: <span className="material-symbols-outlined text-xl">insights</span>,
    },
    {
      href: `/admin/companies/${companyId}/products`,
      label: "Товары",
      icon: <span className="material-symbols-outlined text-xl">inventory_2</span>,
    },
    {
      href: `/admin/companies/${companyId}/services`,
      label: "Услуги",
      icon: <Icon name="design_services" className="text-xl" />,
    },
    {
      href: `/admin/companies/${companyId}/discount`,
      label: "Промокод",
      icon: <Icon name="sell" className="text-xl" />,
    },
    {
      href: `/admin/companies/${companyId}/catalog-import`,
      label: "Импорт каталога",
      icon: <span className="material-symbols-outlined text-xl">upload_file</span>,
    },
    {
      // Фильтр по владельцу объекта, а не по автору действия: нужны правки
      // товаров и профиля этой компании, кто бы их ни делал — она сама или
      // админ за неё. Значок инлайновым SVG: шрифт собран сабсетом, и
      // незнакомое ему имя вышло бы на экран словом.
      href: `/admin/activity?company_id=${companyId}`,
      label: "История",
      icon: <Icon name="history" className="text-xl" />,
    },
  ];

  const verifyButton = (
    <button
      type="button"
      disabled={verifying}
      onClick={toggleVerify}
      className={`flex h-11 items-center justify-center gap-2 whitespace-nowrap rounded-lg px-5 text-sm font-bold text-white shadow-sm transition-all active:scale-95 disabled:opacity-60 md:h-10 ${
        company.is_verified
          ? "bg-amber-500 hover:bg-amber-600"
          : "bg-green-600 hover:bg-green-700"
      }`}
    >
      <span className="material-symbols-outlined text-xl">
        {company.is_verified ? "remove_moderator" : "verified"}
      </span>
      {company.is_verified ? "Снять верификацию" : "Верифицировать"}
    </button>
  );

  return (
    <AdminPage
      title={company.name || "Без названия"}
      description="Редактирование профиля компании"
      breadcrumbs={breadcrumbs}
      actions={
        phone ? (
          // На телефоне шесть кнопок шапки занимали четыре ряда до формы, а
          // главное действие стояло последним. Здесь оно первое и во всю
          // ширину, а ссылки на разделы — списком в шторке.
          <div className="flex flex-col gap-2">
            {verifyButton}
            <button
              type="button"
              onClick={() => setSectionsOpen(true)}
              className="flex h-11 items-center justify-center gap-2 rounded-lg border border-gray-200 bg-white px-5 text-sm font-medium text-gray-700 transition-colors active:bg-gray-50"
            >
              <span className="material-symbols-outlined text-xl">grid_view</span>
              Разделы
            </button>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            {sections.map((section) => (
              <Link
                prefetch={false}
                key={section.href}
                href={section.href}
                className="flex h-10 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-gray-200 bg-white px-5 text-sm font-medium text-gray-700 transition-all hover:bg-gray-50"
              >
                {section.icon}
                {section.label}
              </Link>
            ))}
            {verifyButton}
          </div>
        )
      }
    >
      <ProfileSections
        profile={profile}
        afterVisibility={
          <ToggleSection
            checked={form.orderEmailNotifications}
            onChange={(value) => profile.patchForm({ orderEmailNotifications: value })}
            title="Письма о новых заказах"
            icon="mark_email_unread"
            offIcon="unsubscribe"
            hint={
              form.orderEmailNotifications
                ? company.login_email
                  ? `Каждый новый заказ приходит на ${company.login_email}`
                  : "Каждый новый заказ приходит на почту владельца компании"
                : "Писем не будет. Заказы видны компании только в разделе «Заказы»"
            }
          />
        }
        mainInfoBadge={<VerificationBadge verified={company.is_verified} />}
        mainInfoMeta={
          <div className="flex flex-wrap gap-6">
            <div>
              <span className="mb-1 block text-xs font-medium uppercase tracking-wider text-neutral-text-secondary">
                ID
              </span>
              <p className="font-mono text-sm text-neutral-text">#{company.id}</p>
            </div>
          </div>
        }
      >
        <AccountSection
          refToken={company.ref_token}
          siteOrigin={siteOrigin}
          // Логин и почта разведены по своим строкам: раньше сюда приезжало
          // `login_email || login`, и по одной строке нельзя было понять,
          // привязана почта или это имя пользователя.
          login={company.login}
          loginEmail={company.login_email}
          userId={company.user_id}
          onEmailBound={(email) =>
            profile.setCompany({ ...company, login_email: email })
          }
        />

        {company.account_deleted_at ? (
          <DeletedAccountNotice
            daysLeft={graceDaysLeft(company.account_deleted_at)}
            purged={Boolean(company.account_anonymized_at)}
            busy={deleting}
            onRestore={restoreCompany}
          />
        ) : (
          <DangerZone
            hint="Компания и её каталог скроются с сайта, незавершённые заказы отменятся."
            busy={deleting}
            onDelete={removeCompany}
          />
        )}
      </ProfileSections>

      <SaveBar
        dirty={profile.dirty}
        saving={profile.saving}
        onSave={profile.save}
        onCancel={profile.cancel}
      />

      {phone ? (
        <BottomSheet
          open={sectionsOpen}
          onClose={() => setSectionsOpen(false)}
          title="Разделы"
          subtitle={company.name || "Без названия"}
        >
          <ul className="-mx-1 flex flex-col">
            {sections.map((section) => (
              <li key={section.href}>
                <a
                  href={section.href}
                  className="flex min-h-[52px] w-full items-center gap-3 rounded-xl px-2 py-1.5 text-[15px] font-semibold text-neutral-text transition-colors active:bg-gray-100"
                >
                  <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-gray-100 text-neutral-text-secondary">
                    {section.icon}
                  </span>
                  {section.label}
                </a>
              </li>
            ))}
          </ul>
        </BottomSheet>
      ) : null}
    </AdminPage>
  );
}
