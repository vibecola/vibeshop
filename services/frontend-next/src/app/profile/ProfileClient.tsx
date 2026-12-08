"use client";

import { useRouter } from "next/navigation";

import { ProfileSections } from "@/components/company-profile/ProfileSections";
import { PROFILE_MARK, ProfileTopBar } from "@/components/cabinet/ProfileTopBar";
import { ProfileSkeleton, SaveBar } from "@/components/cabinet/SaveBar";
import { useCompanyProfile } from "@/components/company-profile/useCompanyProfile";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Профиль компании в кабинете — та же форма, что у администратора на
 * /admin/companies/{id}, и это один и тот же код
 * (`src/components/company-profile/`). Здесь остаётся липкая полоса, заголовок
 * страницы и состояния загрузки: верификация, письма о заказах, учётная запись
 * и номер компании — вопросы админского экрана, а не хозяина профиля.
 *
 * Переключателя писем о новых заказах на этом экране нет намеренно: им
 * распоряжается /account, и второе место, где это же поле правят, разъехалось
 * бы с первым молча — обе страницы читают значение при открытии.
 */

export function ProfileClient() {
  const router = useRouter();
  const profile = useCompanyProfile({
    scope: "me",
    // Имя и логотип компании рисует сервер: они в шапке сайдбара и в мобильной
    // шапке. После сохранения каркас
    // обязан перечитаться, иначе меню останется с прежним именем до
    // перезагрузки страницы.
    onSaved: () => router.refresh(),
  });

  return (
    <PageColumn topBar gap={false}>
      <ProfileTopBar
        name={profile.form?.name ?? ""}
        logo={profile.shownLogo}
        published={!!profile.form?.isPublished}
        ready={profile.state === "ready"}
      />

      <div className="pb-3 pt-1 md:pb-6 md:pt-0">
        <h1 className="text-[27px] font-bold leading-[1.08] tracking-[-0.022em] text-neutral-text md:text-4xl md:tracking-tight">
          Профиль компании
        </h1>
        {/* Строки «* — обязательные поля» здесь больше нет: обязательное поле
            одно, и звёздочка рядом с ним говорит то же самое. */}
        <p className="mt-1.5 text-[13px] leading-snug text-neutral-text-secondary md:text-sm">
          Что здесь заполнено, то клиенты видят на странице компании и в карточке
          товара.
        </p>
      </div>

      <div className="flex flex-col gap-3 md:gap-6">
        {profile.state === "loading" ? <ProfileSkeleton /> : null}

        {profile.state === "error" ? (
          <div className="flex flex-col items-center gap-3.5 rounded-xl border border-gray-100 bg-white px-6 py-10 text-center shadow-sm">
            <span className="flex size-14 items-center justify-center rounded-xl bg-red-50">
              <span className="material-symbols-outlined text-[28px] text-red-500">
                wifi_off
              </span>
            </span>
            <div>
              <p className="text-[17px] font-bold tracking-[-0.01em] text-neutral-text">
                Профиль не загрузился
              </p>
              <p className="mt-1.5 text-sm leading-snug text-neutral-text-secondary">
                Проверьте соединение и попробуйте ещё раз.
              </p>
            </div>
            <button
              type="button"
              onClick={profile.reload}
              className="flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-primary text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] sm:w-auto sm:px-6 md:hover:bg-blue-600"
            >
              <span className="material-symbols-outlined text-lg">refresh</span>
              Повторить
            </button>
          </div>
        ) : null}

        {profile.state === "ready" ? (
          <>
            <ProfileSections
              profile={profile}
              // Метка, по которой полоса узнаёт, что карточка видимости ушла
              // под неё. Слот стоит ровно на этом месте, и в кабинете он всё
              // равно пуст: в админке сюда встаёт свой переключатель.
              afterVisibility={
                // Метка нулевой высоты, но как элемент колонки она добавляет
                // ещё один зазор между карточками — его и снимает отступ.
                <div
                  {...{ [PROFILE_MARK]: "" }}
                  aria-hidden="true"
                  className="-mt-3 h-px md:-mt-6"
                />
              }
            />
            <SaveBar
              dirty={profile.dirty}
              saving={profile.saving}
              onSave={profile.save}
              onCancel={profile.cancel}
            />
          </>
        ) : null}
      </div>
    </PageColumn>
  );
}
