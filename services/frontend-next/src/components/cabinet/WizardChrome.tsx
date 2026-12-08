"use client";

import { useEffect, useState } from "react";

import { Icon, type IconName } from "@/components/icons";

/**
 * Рамка мастера по шагам: шапка с полосками, карточка шага, нижняя полоса.
 *
 * Вынесена из онбординга специалиста (`app/expert/setup`), когда появился
 * второй мастер, новый проект комплектации. Причины раскладки разобраны в
 * `notes/screen-expert-setup.md`, здесь только то, что нужно при правке:
 *
 * - подписаны счётчик и текущий шаг, остальные шаги говорят цветом полоски;
 * - карточка появляется переходом, а не keyframes: переход можно развернуть на
 *   полпути, а мастер проходят быстро и возвращаются назад раньше, чем он доиграл;
 * - полоса действий `sticky`, а не `fixed`: она лежит в той же области прокрутки
 *   и под коротким шагом стоит внизу экрана, потому что колонка растянута `grow`;
 * - `flow` ставит кнопки сразу под карточкой, без полосы: у шага, который целиком
 *   помещается на экран, прилипшая белая полоса выглядела отдельной панелью,
 *   которая к тому же отъезжала при прокрутке (комплектация, решение 2026-11-03).
 */

/** Сдвиг появляющегося шага: вперёд справа, назад слева. */
export type WizardDirection = "forward" | "back";

/**
 * Появление шага и возврат наверх. Шаги разной высоты: без возврата человек
 * попадает на середину следующего вопроса. Прокручивается `<main>`, окно здесь
 * не двигается.
 */
export function useWizardStepEnter(step: number): boolean {
  const [entered, setEntered] = useState(false);
  useEffect(() => {
    setEntered(false);
    const frame = requestAnimationFrame(() => setEntered(true));
    document.querySelector("main")?.scrollTo({ top: 0 });
    return () => cancelAnimationFrame(frame);
  }, [step]);
  return entered;
}

export function WizardHeader({
  title,
  actions,
  step,
  total,
  name,
  className = "",
}: {
  title: string;
  /** Выходы из мастера справа от заголовка. */
  actions?: React.ReactNode;
  step: number;
  total: number;
  name: string;
  /** Отступы и прилипание: у мастера без каркаса кабинета шапка стоит снаружи `<main>`. */
  className?: string;
}) {
  return (
    <header className={`border-b border-gray-100 bg-white ${className}`}>
      <div className="mx-auto w-full max-w-page-narrow px-4 md:px-6">
        <div className="flex h-14 items-center justify-between gap-3">
          <span className="text-[15px] font-bold tracking-tight text-neutral-text">{title}</span>
          {actions ? <div className="-mr-2 flex items-center gap-1">{actions}</div> : null}
        </div>

        <div className="flex items-baseline justify-between gap-3 pb-1.5">
          <span className="text-[11px] font-bold uppercase tracking-widest text-neutral-text-secondary">
            Шаг {step} из {total}
          </span>
          <span className="truncate text-[13px] font-bold text-neutral-text">{name}</span>
        </div>
        <div
          className="flex gap-1.5 pb-3"
          role="progressbar"
          aria-valuemin={1}
          aria-valuemax={total}
          aria-valuenow={step}
          aria-label={`Шаг ${step} из ${total}: ${name}`}
        >
          {Array.from({ length: total }, (_, index) => index + 1).map((index) => (
            <span
              key={index}
              className={`h-1.5 flex-1 rounded-full transition-colors duration-slow ease-out ${
                index < step ? "bg-primary" : index === step ? "bg-primary/50" : "bg-gray-200"
              }`}
            />
          ))}
        </div>
      </div>
    </header>
  );
}

export function WizardStepCard({
  step,
  entered,
  direction,
  icon,
  title,
  sub,
  children,
}: {
  step: number;
  entered: boolean;
  direction: WizardDirection;
  /** Без значка заголовок короче на строку: так шаг комплектации помещается на экран. */
  icon?: IconName;
  title: string;
  sub?: string;
  children: React.ReactNode;
}) {
  return (
    <section
      // Ключ по шагу: новая карточка это новый узел, и переход появления
      // начинается с чистого листа.
      key={step}
      // При `prefers-reduced-motion` сдвига нет вовсе: класс сдвига стоит под
      // `motion-safe`, а не гасится вторым правилом поверх первого. Прозрачность
      // остаётся: это не движение, и она помогает понять, что шаг сменился.
      // `relative z-10`: карточка со сдвигом — свой слой, и без номера кнопки под
      // ней рисовались поверх раскрытого списка (город уходил под «Далее»). Пока
      // список раскрыт, карточка выше и прилипшей шапки (z-20): открытый вверх,
      // он уходил под неё. В остальное время шапка над карточкой, как при прокрутке.
      className={`relative z-10 has-[[aria-expanded=true]]:z-30 rounded-2xl border border-gray-100 bg-white p-4 shadow-sm transition-[opacity,transform] duration-base ease-settle md:p-8 ${
        entered
          ? "translate-x-0 opacity-100"
          : `opacity-0 ${
              direction === "forward"
                ? "motion-safe:translate-x-[14px]"
                : "motion-safe:translate-x-[-14px]"
            }`
      }`}
    >
      <div className={`flex items-start gap-3 ${icon ? "mb-5" : "mb-3 md:mb-4"}`}>
        {icon ? (
          <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
            <Icon name={icon} className="text-[24px]" />
          </span>
        ) : null}
        <div className="min-w-0">
          <h1 className="text-[21px] font-bold leading-tight tracking-[-0.01em] text-neutral-text md:text-2xl">
            {title}
          </h1>
          {sub ? (
            <p className="mt-1 text-[13px] leading-snug text-neutral-text-secondary md:text-sm">
              {sub}
            </p>
          ) : null}
        </div>
      </div>

      {children}
    </section>
  );
}

/** Нижняя полоса: кнопки в ряд и необязательная строка под ними. */
export function WizardBar({
  children,
  note,
  flow = false,
}: {
  children: React.ReactNode;
  note?: React.ReactNode;
  /** Кнопки в потоке под карточкой, а не прилипшей полосой внизу. */
  flow?: boolean;
}) {
  if (flow) {
    return (
      <div className="mt-3 flex items-center gap-2 pb-[var(--safe-bottom)] md:mt-4">{children}</div>
    );
  }
  return (
    <div className="sticky bottom-0 z-10 shrink-0 border-t border-gray-100 bg-white/90 pb-[calc(0.75rem+var(--safe-bottom))] pt-3 backdrop-blur-md">
      <div className="mx-auto flex w-full max-w-page-narrow items-center gap-2 px-4 md:px-6">
        {children}
      </div>
      {note ? (
        <p className="mx-auto mt-2 w-full max-w-page-narrow px-4 text-center text-[12px] leading-snug text-neutral-text-secondary md:px-6">
          {note}
        </p>
      ) : null}
    </div>
  );
}

export function WizardBack({ onClick, disabled }: { onClick: () => void; disabled?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label="Назад"
      className="flex size-12 shrink-0 items-center justify-center rounded-xl border border-gray-200 text-neutral-text-secondary transition-[scale,background-color] duration-fast ease-out active:scale-[0.97] disabled:opacity-50 md:hover:bg-gray-50"
    >
      <Icon name="arrow_back" className="text-xl" />
    </button>
  );
}

export function WizardPrimary({
  onClick,
  disabled,
  busy,
  label,
  icon,
}: {
  onClick: () => void;
  disabled?: boolean;
  busy: boolean;
  label: string;
  icon: IconName;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled || busy}
      className="flex h-12 min-w-0 flex-1 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:opacity-60 md:hover:bg-primary-dark"
    >
      <span className="truncate">{label}</span>
      {/* Значок не исчезает на время сохранения, а сменяется вертушкой: пропав,
          он менял бы ширину надписи под самым пальцем ровно в тот момент, когда
          её читают. */}
      <Icon
        name={busy ? "progress_activity" : icon}
        className={`shrink-0 text-xl ${busy ? "animate-spin" : ""}`}
      />
    </button>
  );
}
