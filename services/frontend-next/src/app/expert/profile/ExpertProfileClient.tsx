"use client";

import { useRouter } from "next/navigation";

import { PROFILE_MARK, ProfileTopBar } from "@/components/cabinet/ProfileTopBar";
import { ProfileSkeleton, SaveBar } from "@/components/cabinet/SaveBar";
import { ProfileSections } from "@/components/expert-profile/ProfileSections";
import { SearchIndexingSection } from "@/components/expert-profile/SearchIndexingSection";
import { useExpertProfile } from "@/components/expert-profile/useExpertProfile";
import { useUnsavedGuard } from "@/components/cabinet/useUnsavedGuard";
import { Icon } from "@/components/icons";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Экран «Мой профиль» в кабинете специалиста — порт templates/experts/profile.html
 * и static/js/expert-profile.js.
 *
 * Данные грузятся из браузера, а не отдаются сервером первым кадром. Гейт
 * получает карточку в кратком виде (имя, роль, аватар, публикация), а форме
 * нужна полная — со специализациями, сегментами, городами, контактами и
 * образованием. Отдать её отсюда значило бы держать два источника правды об
 * одной карточке; ровно по этой причине так же устроен профиль компании. Пока
 * данные едут, на месте формы стоит скелетон — как и в оригинале.
 *
 * Вопрос об уходе с несохранёнными правками задаёт `useUnsavedGuard` —
 * общая защита форм кабинета. Оригинал вешал обработчик на каждую
 * ссылку сайдбара поимённо и промахивался мимо всего остального: «назад»,
 * закрытие вкладки, любая ссылка вне меню уводили страницу молча.
 */

export function ExpertProfileClient() {
  const router = useRouter();
  const profile = useExpertProfile({
    // Имя и портрет рисует сервер: они в шапке сайдбара и в нижней панели.
    // Без обновления каркаса меню осталось бы с прежним именем до
    // перезагрузки страницы.
    onSaved: () => router.refresh(),
  });

  useUnsavedGuard(profile.dirty && !profile.saving);

  return (
    <PageColumn topBar gap={false}>
      <ProfileTopBar
        name={profile.form?.fullName ?? ""}
        logo={profile.shownAvatar}
        published={!!profile.form?.isPublished}
        ready={profile.state === "ready"}
        shape="circle"
        fallback="Мой профиль"
      />

      <div className="pb-3 pt-1 md:pb-6 md:pt-0">
        <h1 className="text-[27px] font-bold leading-[1.08] tracking-[-0.022em] text-neutral-text md:text-4xl md:tracking-tight">
          Мой профиль
        </h1>
        <p className="mt-1.5 text-[13px] leading-snug text-neutral-text-secondary md:text-sm">
          Что здесь заполнено, то клиенты видят на вашей странице и рядом с работами.
        </p>
      </div>

      <div className="flex flex-col gap-3 md:gap-6">
        {profile.state === "loading" ? <ProfileSkeleton /> : null}

        {profile.state === "error" ? (
          <div className="flex flex-col items-center gap-3.5 rounded-xl border border-gray-100 bg-white px-6 py-10 text-center shadow-sm">
            <span className="flex size-14 items-center justify-center rounded-xl bg-red-50">
              <Icon name="cloud_off" className="text-[28px] text-red-500" />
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
              <Icon name="refresh" className="text-lg" />
              Повторить
            </button>
          </div>
        ) : null}

        {profile.state === "ready" ? (
          <>
            <ProfileSections
              profile={profile}
              afterVisibility={
                // Метка нулевой высоты, но как элемент колонки она добавляет
                // ещё один зазор между карточками — его и снимает отступ.
                <>
                  <div
                    {...{ [PROFILE_MARK]: "" }}
                    aria-hidden="true"
                    className="-mt-3 h-px md:-mt-6"
                  />
                  {/* Согласие на показ в поисковиках — только в кабинете: дать
                      его за специалиста админ не может. Сохраняется сразу. */}
                  <SearchIndexingSection />
                </>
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
