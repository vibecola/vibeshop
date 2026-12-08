"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon, type IconName } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import {
  GUIDES,
  guideChoices,
  installSubtitle,
  type GuideId,
  type InstallAnchor,
  type InstallGlyph,
  type InstallGuide,
  type InstallOs,
  type StepKey,
} from "@/lib/pwa-install";

import { usePwaInstall } from "./usePwaInstall";

/**
 * Шторка «Установите Благоустрой»: шаги под браузер, который определила
 * `detectInstallTarget`, или одна кнопка там, где браузер ставит сам.
 *
 * Все шаги видны сразу, без карусели. После первого же нажатия системное меню
 * закрывает шторку, и дальше человек идёт по памяти: он должен успеть
 * прочитать названия пунктов, а не листать их по одному.
 *
 * Иллюстрации — вёрстка, а не скриншоты: реплика кнопки с той же формой и той
 * же подписью, что у человека на экране. Данные шагов лежат в
 * `lib/pwa-install.ts`, здесь только их отрисовка.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  /** Компании обещаем уведомления о заказах; у специалиста их нет. */
  company: boolean;
};

const GLYPH_ICONS: Record<Exclude<InstallGlyph, "share">, IconName> = {
  "dots-horizontal": "more_horiz",
  "dots-vertical": "more_vert",
  "chevron-down": "keyboard_arrow_down",
  "add-box": "add_box",
  install: "download",
  open: "open_in_new",
};

/**
 * «Поделиться» рисуется своим контуром: в Material Symbols это три точки с
 * линиями, а человек ищет квадрат со стрелкой вверх, как в iOS и macOS.
 */
function Glyph({ name, className = "" }: { name: InstallGlyph; className?: string }) {
  if (name !== "share") return <Icon name={GLYPH_ICONS[name]} className={className} />;
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      width="1em"
      height="1em"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M12 15V3M8 7l4-4 4 4M7 11H5.5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h13a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1H17" />
    </svg>
  );
}

/** Обводка «нажать сюда»: одна на все реплики, иначе их четыре. */
const RING = "shadow-[0_0_0_2px_var(--color-primary),0_0_0_6px_rgb(19_127_236/0.18)]";

function KeyView({ step }: { step: StepKey }) {
  switch (step.kind) {
    case "icon":
      return (
        <span
          className={`flex size-10 items-center justify-center bg-white text-primary-dark ${RING} ${
            step.shape === "circle" ? "rounded-full" : "rounded-[10px]"
          }`}
        >
          <Glyph name={step.glyph} className="text-[22px]" />
        </span>
      );
    case "tile":
      return (
        <span
          className={`flex items-center ${step.below ? "flex-col gap-2.5 pt-1" : "gap-3.5"}`}
        >
          <span
            className={`flex shrink-0 items-center justify-center text-primary-dark ${RING} ${
              step.below ? "size-12 bg-[#eef0f2]" : "size-10 bg-white"
            } ${step.shape === "circle" ? "rounded-full" : "rounded-xl"}`}
          >
            <Glyph name={step.glyph} className="text-2xl" />
          </span>
          <span
            className={
              step.below
                ? "whitespace-pre-line text-center text-[13px] leading-tight text-neutral-text"
                : "text-[15px] font-bold text-neutral-text"
            }
          >
            {step.label}
          </span>
        </span>
      );
    case "row":
      return (
        <span
          className={`flex min-h-10 items-center gap-2.5 rounded-[10px] bg-white py-2 pl-3.5 pr-3 text-[15px] font-bold leading-tight text-neutral-text ${RING}`}
        >
          {step.label}
          {step.glyph ? (
            <Glyph name={step.glyph} className="shrink-0 text-xl text-primary-dark" />
          ) : null}
        </span>
      );
    case "button":
      return (
        <span
          className={`flex h-10 items-center rounded-[10px] bg-white px-3.5 text-[15px] font-bold text-primary-dark ${RING}`}
        >
          {step.label}
        </span>
      );
  }
}

function Steps({ guide }: { guide: InstallGuide }) {
  return (
    <ol className="flex flex-col gap-4">
      {guide.steps.map((step, index) => (
        <li key={index} className="flex gap-3">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-blue-50 text-sm font-bold text-primary-dark">
            {index + 1}
          </span>
          {/* Левое поле под обводку реплики: её тень выходит за край на 6px. */}
          <div className="flex min-w-0 flex-1 flex-col items-start gap-2.5 pl-1.5 pt-0.5">
            <p className="-ml-1.5 text-[15px] leading-snug text-neutral-text">{step.text}</p>
            <KeyView step={step.key} />
          </div>
        </li>
      ))}
    </ol>
  );
}

/**
 * Метка «Начните здесь» у того края экрана, где у браузера кнопка первого шага.
 *
 * Положение приблизительное по устройству: на панели браузера страница
 * рисовать не может, а адресную строку в Safari, Chrome и Firefox человек
 * волен переставить. Поэтому метка только показывает сторону, а что именно
 * нажимать, нарисовано репликой в первом шаге.
 */
function Bubble({ children }: { children: React.ReactNode }) {
  return (
    <span className="rounded-lg bg-primary-dark px-2.5 py-1.5 text-[13px] font-bold text-white">
      {children}
    </span>
  );
}

const BOTTOM_ALIGN = {
  "bottom-left": "items-start",
  "bottom-center": "items-center",
  "bottom-right": "items-end",
} as const;

/** Половина острия: квадрат 10px, повёрнутый углом. */
const TIP_HALF = 5;
/** Поле подвала шторки на телефоне (`px-4` в `BottomSheet`). */
const SHEET_GUTTER = 16;
/** Отступ верхней метки от края экрана (`right-2`). */
const TOP_GUTTER = 8;
/** Куда встаёт остриё, когда браузер своего отступа не назвал. */
const DEFAULT_INSET = 45;

/** Поле острия внутри метки, чтобы его середина встала в `inset` от края экрана. */
function tipMargin(inset: number | undefined, gutter: number): number {
  return Math.max(TIP_HALF, (inset ?? DEFAULT_INSET) - gutter - TIP_HALF);
}

function BottomPointer({ anchor, inset }: { anchor: keyof typeof BOTTOM_ALIGN; inset?: number }) {
  return (
    <div className={`flex flex-col drop-shadow-[0_2px_6px_rgb(0_0_0/0.25)] ${BOTTOM_ALIGN[anchor]}`}>
      <Bubble>Начните здесь</Bubble>
      <span
        className="-mt-[5px] size-2.5 rotate-45 bg-primary-dark"
        style={anchor === "bottom-center" ? undefined : { marginInline: tipMargin(inset, SHEET_GUTTER) }}
      />
    </div>
  );
}

function TopPointer({ open, inset }: { open: boolean; inset?: number }) {
  return (
    <div
      aria-hidden="true"
      className={`pointer-events-none fixed right-2 top-[calc(env(safe-area-inset-top,0px)+0.375rem)] z-[60] flex flex-col items-end transition-opacity duration-base ${
        open ? "opacity-100" : "opacity-0"
      }`}
    >
      <span
        className="-mb-[5px] size-2.5 rotate-45 bg-primary-dark"
        style={{ marginRight: tipMargin(inset ?? TOP_GUTTER + 16 + TIP_HALF, TOP_GUTTER) }}
      />
      <Bubble>Начните здесь</Bubble>
    </div>
  );
}

function Benefits({ os, company }: { os: InstallOs; company: boolean }) {
  const items: { icon: IconName; text: string }[] =
    os === "desktop"
      ? [
          { icon: "computer", text: "Своё окно, не теряется среди вкладок" },
          { icon: "grid_view", text: "Запуск с рабочего стола или панели задач" },
        ]
      : [
          { icon: "grid_view", text: "Значок на главном экране, вход в одно касание" },
          { icon: "mobile", text: "На весь экран, без адресной строки" },
        ];
  if (company) items.push({ icon: "notifications", text: "Уведомления о новых заказах" });

  return (
    <ul className="flex flex-col gap-3">
      {items.map((item) => (
        <li key={item.text} className="flex items-center gap-3 text-[15px] text-neutral-text">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-[10px] bg-[#f0f2f4] text-primary-dark">
            <Icon name={item.icon} className="text-xl" />
          </span>
          {item.text}
        </li>
      ))}
    </ul>
  );
}

function PrimaryButton({
  onClick,
  busy = false,
  icon,
  children,
}: {
  onClick: () => void;
  busy?: boolean;
  icon: IconName;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy}
      className="flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-primary-dark text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 md:hover:bg-[#094bb0]"
    >
      <Icon name={busy ? "progress_activity" : icon} className={`text-xl ${busy ? "animate-spin" : ""}`} />
      {children}
    </button>
  );
}

function CopyLink() {
  const toast = useToast();

  async function copy() {
    try {
      await navigator.clipboard.writeText(window.location.href);
      toast("Ссылка скопирована");
    } catch {
      toast("Не получилось скопировать. Скопируйте адрес из строки вверху", "error");
    }
  }

  return (
    <button
      type="button"
      onClick={() => void copy()}
      className="flex h-12 w-full items-center justify-center gap-2 rounded-xl border-[1.5px] border-primary-dark bg-white text-[15px] font-bold text-primary-dark transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-blue-50"
    >
      <Icon name="content_copy" className="text-xl" />
      Скопировать ссылку
    </button>
  );
}

function Note({ children }: { children: React.ReactNode }) {
  return (
    <p className="rounded-xl bg-[#f6f7f8] px-3.5 py-3 text-sm leading-snug text-neutral-text-secondary">
      {children}
    </p>
  );
}

export function InstallSheet({ open, onClose, company }: Props) {
  const { target, justInstalled, prompt } = usePwaInstall();
  const phone = usePhone();
  /** Браузер, выбранный руками вместо определённого. */
  const [picked, setPicked] = useState<GuideId | null>(null);
  const [choosing, setChoosing] = useState(false);
  /** «Показать шаги» вместо системного окна: когда оно не появилось. */
  const [manual, setManual] = useState(false);
  const [prompting, setPrompting] = useState(false);

  // Закрытая шторка не размонтируется, поэтому список браузеров, открытый в
  // прошлый раз, встретил бы человека вместо инструкции. Выбранный браузер при
  // этом остаётся: поправив определение один раз, поправлять его снова незачем.
  useEffect(() => {
    if (!open) setChoosing(false);
  }, [open]);

  const os: InstallOs = target?.os ?? "ios";
  const guide = GUIDES[picked ?? target?.guide ?? "unsupported"];
  const installed = target?.kind === "installed" || justInstalled;
  const canPrompt = target?.kind === "prompt" && !picked && !manual;
  const showSteps = Boolean(target) && !installed && !canPrompt && !choosing;

  async function install() {
    setPrompting(true);
    const outcome = await prompt();
    setPrompting(false);
    // Окно не открылось вовсе (событие уже израсходовано): не оставлять
    // человека с кнопкой, которая ничего не делает.
    if (outcome === null) setManual(true);
  }

  const anchor: InstallAnchor = showSteps && phone && guide.mode !== "unsupported" ? guide.anchor : null;
  const bottomAnchor = anchor && anchor !== "top-right" ? anchor : null;

  const title = installed
    ? "Приложение установлено"
    : showSteps && guide.mode === "open-in-browser"
      ? "Сначала откройте сайт в браузере"
      : "Установите Благоустрой";
  const subtitle = installed
    ? undefined
    : showSteps && guide.mode === "open-in-browser"
      ? "Ссылка открылась внутри другого приложения. Отсюда установить не получится"
      : installSubtitle(os);

  return (
    <>
      <BottomSheet
        open={open}
        onClose={onClose}
        title={title}
        subtitle={subtitle}
        footer={
          canPrompt && !choosing ? (
            <PrimaryButton onClick={() => void install()} busy={prompting} icon="download">
              Установить
            </PrimaryButton>
          ) : undefined
        }
        // Метка плавает, а не стоит подвалом: подвал отнимал у шагов полосу во
        // всю ширину ради метки в одном её углу.
        floating={
          bottomAnchor ? <BottomPointer anchor={bottomAnchor} inset={guide.anchorInset} /> : undefined
        }
      >
        {/* Нижнее поле ростом с метку: последний шаг докручивается из-под неё. */}
        <div className={`flex flex-col gap-4 ${bottomAnchor ? "pb-8" : ""}`}>
          {!target ? (
            <p className="py-6 text-center text-sm text-neutral-text-secondary">Определяем устройство…</p>
          ) : installed ? (
            <div className="flex flex-col items-center gap-3 py-4 text-center">
              <Icon name="check_circle" className="text-5xl text-emerald-500" />
              <p className="text-[15px] leading-snug text-neutral-text">
                {os === "desktop"
                  ? "Значок Благоустроя уже на рабочем столе. Открывайте кабинет с него."
                  : "Значок Благоустроя уже на главном экране. Открывайте кабинет с него."}
              </p>
            </div>
          ) : choosing ? (
            <ul className="-mx-2 flex flex-col">
              {guideChoices(os).map((id) => {
                const current = id === guide.id;
                return (
                  <li key={id}>
                    <button
                      type="button"
                      onClick={() => {
                        setPicked(id);
                        setChoosing(false);
                      }}
                      className="flex min-h-12 w-full items-center justify-between gap-3 rounded-xl px-2 py-2.5 text-left text-[15px] text-neutral-text transition-colors duration-fast ease-out active:bg-gray-100 md:hover:bg-gray-50"
                    >
                      <span className={current ? "font-bold" : ""}>{GUIDES[id].name}</span>
                      {current ? <Icon name="check" className="shrink-0 text-xl text-primary-dark" /> : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : canPrompt ? (
            <>
              <Benefits os={os} company={company} />
              <Note>Браузер спросит подтверждение. Нажмите «Установить» ещё раз в его окне.</Note>
              <button
                type="button"
                onClick={() => setManual(true)}
                className="min-h-11 self-center px-3 text-sm text-neutral-text-secondary underline-offset-2 md:hover:underline"
              >
                Окно не появилось? Показать шаги
              </button>
            </>
          ) : guide.mode === "prompt-only" ? (
            // Браузер ставит своим окном, а окна сейчас нет. Шагов через меню
            // не показываем: чаще всего причина в том, что кабинет уже стоит.
            <>
              <p className="text-[15px] leading-snug text-neutral-text">
                Браузер сейчас не предлагает установку. Обычно это значит, что приложение уже стоит на
                этом телефоне: поищите значок Благоустроя на главном экране.
              </p>
              <Note>Значка нет? Обновите страницу и нажмите «Установить» ещё раз.</Note>
              <PrimaryButton onClick={() => window.location.reload()} icon="refresh">
                Обновить страницу
              </PrimaryButton>
              <button
                type="button"
                onClick={() => setChoosing(true)}
                className="min-h-11 self-center px-3 text-sm text-neutral-text-secondary underline-offset-2 md:hover:underline"
              >
                У меня другой браузер
              </button>
            </>
          ) : (
            <>
              <div className="flex min-h-11 items-center justify-between gap-2 rounded-[10px] bg-[#f6f7f8] pl-3 pr-1">
                <span className="min-w-0 text-sm leading-snug text-neutral-text">
                  Инструкция для {guide.forName}
                </span>
                <button
                  type="button"
                  onClick={() => setChoosing(true)}
                  className="min-h-11 shrink-0 px-2 text-sm font-bold text-primary-dark"
                >
                  Другой браузер
                </button>
              </div>

              {guide.mode === "unsupported" ? (
                <>
                  <p className="text-[15px] leading-snug text-neutral-text">
                    Этот браузер не умеет ставить сайты как приложения. Откройте кабинет в Chrome, Edge
                    или Яндекс Браузере и вернитесь на эту страницу.
                  </p>
                  <CopyLink />
                </>
              ) : (
                <Steps guide={guide} />
              )}

              {guide.mode === "open-in-browser" ? (
                <>
                  <div className="flex items-center gap-3 text-sm text-neutral-text-secondary">
                    <span className="h-px flex-1 bg-gray-200" />
                    или
                    <span className="h-px flex-1 bg-gray-200" />
                  </div>
                  <CopyLink />
                  <p className="text-center text-sm text-neutral-text-secondary">
                    и вставьте её в адресную строку Safari или Chrome
                  </p>
                </>
              ) : null}

              {guide.note ? <Note>{guide.note}</Note> : null}
            </>
          )}
        </div>
      </BottomSheet>

      {anchor === "top-right" ? <TopPointer open={open} inset={guide.anchorInset} /> : null}
    </>
  );
}
