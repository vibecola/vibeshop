"use client";

import {
  useWizardStepEnter,
  WizardBack,
  WizardBar,
  WizardHeader,
  WizardPrimary,
  WizardStepCard,
} from "@/components/cabinet/WizardChrome";
import { Icon } from "@/components/icons";
import { logoutAndLeave } from "@/lib/auth-client";
import { TOTAL_STEPS } from "@/lib/expert-setup";

import { STEP_ICONS, StepBody } from "./steps";
import { useExpertSetup } from "./useExpertSetup";
import Link from "next/link";

/**
 * Мастер настройки профиля специалиста — экран.
 *
 * Каркаса кабинета здесь нет намеренно, и это не упрощение, а порт поведения.
 * Оригинал расширял `experts/dashboard.html`, но меню в нём было выключено
 * (`lockSidebarForSetup` в auth-guard.js) до тех пор, пока профиль не создан:
 * до заполнения имени в кабинете нечего показывать, а `requireSpecialistUser`
 * уводит с любого его адреса обратно сюда. То есть панель из пяти кнопок, ни
 * одна из которых никуда не ведёт, — не навигация, а ловушка: человек жмёт и
 * возвращается на то же место. Выключенное меню решало это тем же способом,
 * только оставляя на экране пять серых пятен.
 *
 * Поэтому здесь одна колонка и один выход наружу — «Выйти» в шапке. Он же был
 * единственным живым пунктом и в оригинале.
 *
 * Высота — `--app-h` (`svh`, в установленном приложении плюс верхняя зона, см.
 * globals.css) с прокруткой внутри `<main>`, как у кабинета: верхняя
 * безопасная зона стоит СНАРУЖИ области прокрутки, иначе на прокрутке
 * содержимое проезжает под часы установленного приложения. Полоса действий
 * внизу — `sticky`, а не `fixed`: `fixed bottom-0` отмеряется от края окна, а
 * не от области прокрутки.
 */

export function SetupClient() {
  const setup = useExpertSetup();
  const { state, step, meta, direction, busy, profile } = setup;

  const entered = useWizardStepEnter(step);

  const primaryLabel =
    busy
      ? "Сохраняем…"
      : step === TOTAL_STEPS
        ? "Завершить"
        : step === 1
          ? "Продолжить"
          : "Далее";

  // «Пропустить» есть у необязательных шагов, кроме последнего: там главная
  // кнопка и так завершает мастер, а пропустить набранное описание — это не
  // действие, которого кто-нибудь хочет.
  const showSkip = meta.optional && step !== TOTAL_STEPS;

  return (
    /* `cabinet-root` — метка из globals.css: документ под этим экраном не
       прокручивается и не пружинит. Прокрутка резинкой на iOS уносит с собой
       весь fixed-слой, а полоса действий обязана стоять на месте. */
    <div className="cabinet-root flex h-[var(--app-h)] w-full flex-col overflow-hidden bg-[#f7f8fa] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]">
      <WizardHeader
        title="Настройка профиля"
        step={step}
        total={TOTAL_STEPS}
        name={meta.name}
        className="shrink-0 pt-[env(safe-area-inset-top)]"
        actions={
          <>
            {/* После первого шага профиль уже создан и гейт больше не держит:
                дальше можно заполнить из кабинета. Раньше выходов было два:
                «Пропустить» пять раз или выйти из аккаунта. */}
            {step > 1 ? (
              <Link
                href="/expert/portfolio"
                className="flex h-10 items-center gap-1.5 rounded-lg px-2 text-[13px] font-bold text-primary transition-colors md:hover:text-primary-dark"
              >
                Заполнить позже
              </Link>
            ) : null}
            <button
              type="button"
              onClick={() => void logoutAndLeave()}
              className="flex h-10 items-center gap-1.5 rounded-lg px-2 text-[13px] font-bold text-neutral-text-secondary transition-colors md:hover:text-red-500"
            >
              <Icon name="logout" className="text-lg" />
              Выйти
            </button>
          </>
        }
      />

      <main className="flex flex-1 flex-col overflow-y-auto overscroll-contain">
        {/* `grow`, а не `flex-1`: базис в ноль отдал бы высоту колонки на откуп
            минимальному размеру содержимого, а здесь она должна быть
            естественной и растягиваться до низа только на коротком шаге —
            тогда полоса действий стоит внизу экрана, а не под карточкой. */}
        <div className="mx-auto w-full max-w-page-narrow grow px-4 py-5 md:px-6 md:py-8">
          {state === "loading" ? <Skeleton /> : null}

          {state === "error" ? (
            <ErrorCard onRetry={setup.reload} />
          ) : state === "ready" ? (
            <>
              {step === 1 && !profile ? (
                <p className="mb-4 text-[15px] leading-normal text-neutral-text-secondary">
                  Добро пожаловать. Заполним профиль: это займёт пару минут.
                </p>
              ) : null}

              <WizardStepCard
                step={step}
                entered={entered}
                direction={direction}
                icon={STEP_ICONS[step]}
                title={meta.title}
                sub={meta.sub}
              >
                <StepBody setup={setup} />
              </WizardStepCard>
            </>
          ) : null}
        </div>

        {/* Полоса прилипает к низу области прокрутки, а под коротким шагом
            просто стоит внизу экрана: колонка растянута `grow`. Своего
            отступа под нижнюю панель здесь не нужно — панели на этом экране
            нет, а нижнюю безопасную зону берём общей переменной, той же, что
            берут все, кто стоит на нижнем крае. */}
        {state === "ready" ? (
          <WizardBar
            note={
              // Строка стоит всё время, пока шаг необязательный, а не только пока
              // он пуст: появляясь и исчезая на первом введённом символе, она
              // двигала бы полосу кнопок под пальцем.
              showSkip ? "Этот шаг необязательный. Всё можно заполнить позже, в профиле." : undefined
            }
          >
            {step > 1 ? <WizardBack onClick={setup.back} disabled={busy} /> : null}

            {showSkip ? (
              <button
                type="button"
                onClick={setup.skip}
                disabled={busy}
                className="flex h-12 shrink-0 items-center rounded-xl px-3 text-[15px] font-bold text-neutral-text-secondary transition-[scale,color] duration-fast ease-out active:scale-[0.97] disabled:opacity-50 md:hover:text-neutral-text"
              >
                Пропустить
              </button>
            ) : null}

            <WizardPrimary
              onClick={() => void setup.forward()}
              busy={busy}
              label={primaryLabel}
              icon={step === TOTAL_STEPS ? "check" : "arrow_forward"}
            />
          </WizardBar>
        ) : null}
      </main>
    </div>
  );
}

function Skeleton() {
  return (
    <div className="animate-pulse rounded-2xl border border-gray-100 bg-white p-4 shadow-sm md:p-8">
      <div className="mb-5 flex items-start gap-3">
        <div className="size-11 shrink-0 rounded-xl bg-gray-200" />
        <div className="flex-1 space-y-2 pt-1">
          <div className="h-5 w-1/2 rounded bg-gray-200" />
          <div className="h-3 w-3/4 rounded bg-gray-100" />
        </div>
      </div>
      <div className="h-[52px] w-full rounded-lg bg-gray-100" />
    </div>
  );
}

function ErrorCard({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="flex flex-col items-center gap-4 rounded-2xl border border-gray-100 bg-white p-8 text-center shadow-sm">
      <Icon name="cloud_off" className="text-[44px] text-gray-300" />
      <div>
        <p className="text-[17px] font-bold text-neutral-text">Не удалось загрузить</p>
        <p className="mt-1 text-sm text-neutral-text-secondary">
          Проверьте связь и попробуйте ещё раз.
        </p>
      </div>
      <button
        type="button"
        onClick={onRetry}
        className="flex h-11 items-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-primary-dark"
      >
        <Icon name="refresh" className="text-xl" />
        Повторить
      </button>
    </div>
  );
}
