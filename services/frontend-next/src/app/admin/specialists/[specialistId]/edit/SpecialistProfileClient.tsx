"use client";

import { useState } from "react";

import { AccountSection } from "@/components/admin/AccountSection";
import { AdminPage } from "@/components/admin/AdminPage";
import { DangerZone } from "@/components/admin/DangerZone";
import { Icon } from "@/components/icons";
import { ProfileSkeleton, SaveBar } from "@/components/cabinet/SaveBar";
import { FIELD, ToggleSection } from "@/components/cabinet/sections";
import { ProfileSections } from "@/components/expert-profile/ProfileSections";
import { useExpertProfile } from "@/components/expert-profile/useExpertProfile";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { apiFetch, errorFrom } from "@/lib/auth-client";
import { expertApi } from "@/lib/expert-profile";

/**
 * Профиль специалиста глазами администратора — порт admin-edit-specialist.js.
 *
 * Сама форма общая с кабинетом (`src/components/expert-profile/`): экран тот
 * же, и вторая его копия разъехалась бы с первой на первой же правке лимита.
 * Здесь остаётся ровно то, чего специалист про себя не решает: роль,
 * верификация, учётная запись и удаление.
 *
 * Что переезд починил, кроме адреса страницы:
 *
 *  • **города сохраняются.** Оригинал слал их полем `cities` внутри
 *    `PATCH /api/specialists/{id}`, а `SpecialistUpdate` такого поля не имеет:
 *    Pydantic молча выбрасывал его, и ответ приходил `200`. Теперь города
 *    уходят в `PUT /{id}/cities` — ту же ручку, что зовёт кабинет;
 *  • **специализации сохраняются.** Оригинал звал несуществующий
 *    `/api/specialists/{id}/specializations/{id}` внутри `Promise.all` без
 *    проверки ответа: 404 никуда не попадал. Настоящий адрес живёт в роутере
 *    специализаций, и он у админа свой;
 *  • **публикация больше не притворяется.** `SpecialistUpdate` её не
 *    принимает, поэтому карточка показывает состояние словом, а не тумблером,
 *    который ничего не меняет;
 *  • секция «Создать аккаунт» убрана: маршрут `/edit` приходил с `is_new`
 *    всегда `False`, и разметка с обработчиками не открывалась никогда.
 */

export function SpecialistProfileClient({ specialistId }: { specialistId: number }) {
  const toast = useToast();
  const confirm = useConfirm();
  const [deleting, setDeleting] = useState(false);

  const profile = useExpertProfile({ scope: specialistId });
  const { form, patch, state } = profile;

  const { leave } = useUnsavedGuard(profile.dirty && !profile.saving);

  async function removeSpecialist() {
    const ok = await confirm({
      title: "Удалить аккаунт специалиста",
      // Удаляется аккаунт, а не одна карточка — тем же путём, что у самого
      // специалиста на /account. За карточкой без пользователя аккаунта нет,
      // и вернуть её нечем: обещать тридцать дней там было бы неправдой.
      message: profile.profile?.user_id
        ? "Профиль и все его работы будут скрыты с сайта. Аккаунт можно вернуть в течение 30 дней."
        : "Профиль и все его работы перестанут быть видны. Отменить это действие нельзя.",
      confirmLabel: "Удалить",
      cancelLabel: "Отмена",
      danger: true,
      icon: "delete_forever",
    });
    if (!ok) return;

    setDeleting(true);
    try {
      const response = await apiFetch(expertApi(specialistId).profile, {
        method: "DELETE",
      });
      if (!response || (!response.ok && response.status !== 204)) {
        toast(await errorFrom(response, "Не удалось удалить специалиста"), "error");
        return;
      }
      // Удалённый специалист правок уже не держит: уходим без вопроса.
      leave("/admin/specialists");
    } finally {
      setDeleting(false);
    }
  }

  const breadcrumbs = (
    // Обычный <a>, а не next/link: клиентский переход прошёл бы мимо
    // beforeunload, и правки потерялись бы без единого вопроса.
    <nav className="flex items-center gap-1.5 text-sm text-neutral-text-secondary">
      <a href="/admin/specialists" className="transition-colors hover:text-primary">
        Специалисты
      </a>
      <span className="material-symbols-outlined text-base">chevron_right</span>
      <span className="min-w-0 truncate font-medium text-neutral-text">
        {state === "loading" ? "Загрузка..." : (form?.fullName || "Без имени")}
      </span>
    </nav>
  );

  if (state === "error") {
    return (
      <AdminPage title="Профиль специалиста" breadcrumbs={breadcrumbs}>
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-5xl text-red-400">
            error_outline
          </span>
          <div className="flex flex-col gap-1">
            <p className="font-semibold text-neutral-text">Не удалось загрузить профиль</p>
            <p className="text-sm text-neutral-text-secondary">
              Специалист не найден или произошла ошибка.
            </p>
          </div>
          <a
            href="/admin/specialists"
            className="flex items-center gap-2 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            <span className="material-symbols-outlined text-lg">arrow_back</span>
            Вернуться к списку
          </a>
        </div>
      </AdminPage>
    );
  }

  if (state === "loading" || !form) {
    return (
      <AdminPage
        title="Профиль специалиста"
        description="Редактирование профиля специалиста"
        breadcrumbs={breadcrumbs}
      >
        <ProfileSkeleton />
      </AdminPage>
    );
  }

  return (
    <AdminPage
      title={form.fullName || "Без имени"}
      description="Редактирование профиля специалиста"
      breadcrumbs={breadcrumbs}
      actions={
        <div className="flex flex-wrap items-center gap-3">
          {/* Кнопки «Карточка» рядом больше нет. Отдельной страницы просмотра
              не осталось: она показывала ровно эти же поля, только не давала их
              менять, и `/admin/specialists/{id}` теперь отвечает
              переадресацией сюда. Ссылка вела бы на саму себя. */}
          {/* Фильтр по владельцу объекта, а не по автору: нужны правки проектов,
              статей и профиля этого специалиста, кто бы их ни делал — он сам или
              админ за него. Значок инлайновым SVG: шрифт собран сабсетом, и
              незнакомое ему имя вышло бы на экран словом. */}
          <a
            href={`/admin/activity?specialist_id=${specialistId}`}
            className="flex h-10 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-gray-200 bg-white px-5 text-sm font-medium text-gray-700 transition-all hover:bg-gray-50"
          >
            <Icon name="history" className="text-xl" />
            История
          </a>
          <a
            href={`/admin/specialists/${specialistId}/projects`}
            className="flex h-10 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-gray-200 bg-white px-5 text-sm font-medium text-gray-700 transition-all hover:bg-gray-50"
          >
            <span className="material-symbols-outlined text-xl">home_work</span>
            Проекты
          </a>
        </div>
      }
    >
      <ProfileSections
        profile={profile}
        afterVisibility={
          <ToggleSection
            checked={form.isVerified}
            onChange={(isVerified) => patch({ isVerified })}
            title={form.isVerified ? "Специалист верифицирован" : "Не верифицирован"}
            icon="verified"
            offIcon="gpp_maybe"
            hint={
              form.isVerified
                ? "Рядом с именем стоит отметка проверенного специалиста"
                : "Отметки проверенного специалиста нет"
            }
          />
        }
        mainInfoExtra={
          <div>
            <label
              htmlFor="specialist-role"
              className="mb-1.5 block text-[13px] font-bold text-gray-700"
            >
              Роль
            </label>
            <select
              id="specialist-role"
              value={form.role === "master" ? "master" : "expert"}
              onChange={(event) => patch({ role: event.target.value })}
              className={`${FIELD} md:max-w-60`}
            >
              <option value="expert">Эксперт</option>
              <option value="master">Мастер</option>
            </select>
            <p className="mt-1.5 text-xs leading-snug text-neutral-text-secondary">
              У эксперта и мастера разные направления работы. Смена роли убирает
              специалиста из подборки на главной.
            </p>
          </div>
        }
      >
        {/* Учётной записи может не быть вовсе: карточку специалиста админ
            заводит и сам, без пользователя за ней. Привязывать почту тогда не
            к чему, и пустой блок с полем предлагал бы несуществующее действие. */}
        {profile.profile?.user_id ? (
          <AccountSection
            login={profile.profile.login ?? null}
            loginEmail={profile.profile.login_email ?? null}
            userId={profile.profile.user_id}
            onEmailBound={(email) =>
              profile.setProfile((prev) => (prev ? { ...prev, login_email: email } : prev))
            }
          />
        ) : null}

        <DangerZone
          hint="Удаление профиля скрывает специалиста и все его работы."
          busy={deleting}
          onDelete={removeSpecialist}
        />
      </ProfileSections>

      <SaveBar
        dirty={profile.dirty}
        saving={profile.saving}
        onSave={profile.save}
        onCancel={profile.cancel}
      />
    </AdminPage>
  );
}
