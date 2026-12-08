"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { AccountAvatar, AccountRow } from "@/components/accounts/AccountRow";
import { Icon, type IconName } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  addAccountHref,
  fetchAccounts,
  MAX_ACCOUNTS,
  forgetAccount,
  reloginHref,
  switchAccount,
  type SavedAccount,
} from "@/lib/accounts";
import { logoutAndLeave } from "@/lib/auth-client";
import { latestChangelogDate } from "@/lib/changelog";
import { whatsNewReadUntil } from "@/lib/tour-progress";
import type { TourAudience, TourFeatures } from "@/lib/tours";

import type { AccountSheet } from "./BottomNav";
import { BottomSheet } from "./BottomSheet";
import { NavLink } from "./NavLink";
import { confirmLeaveHere, isLeaveGuarded } from "./useUnsavedGuard";

/**
 * Переключатель аккаунтов кабинета (NEC-584): кто ещё входил на этом
 * устройстве, «Добавить аккаунт», настройки и выход.
 *
 * Живёт в шапке сайдбара, там, где и так написано, кто вы: логотип, название,
 * под ним роль и логин, справа стрелка. Нажимаешь на то, кто ты, и выбираешь,
 * кем быть; так устроены Slack, Notion и Linear, и объяснять это не нужно.
 * Первая версия стояла в подвале строкой «Аккаунт» со стрелкой, на месте
 * прежнего «Выйти», и читалась как ссылка неизвестно куда. Подвал вернулся к
 * привычному: ссылка «Аккаунт» в настройки с плашкой про почту.
 *
 * Панель устроена как меню аккаунта Google: текущий аккаунт крупно наверху, под
 * именем «Настройки» и «Выйти», ниже раздел «Другие аккаунты на этом
 * устройстве» только для переключения, затем «Добавить аккаунт». Выход стоит у
 * аккаунта, из которого выходят, а не через черту в самом низу.
 *
 * Рамок две, содержимое одно (`AccountPanel`): на десктопе панель всплывает под
 * шапкой (сбоку от неё, когда сайдбар свёрнут в иконки), на телефоне карточка в
 * ящике «Ещё» открывает ту же панель шторкой. Список спрашивается при
 * открытии, а не при загрузке страницы: кабинет открывают сотни раз на один
 * переход в другой аккаунт.
 */

export type SwitcherMe = {
  /** Название компании, имя специалиста или логин админа. */
  title: string;
  /** Роль и логин: «Компания · nec584_shop». */
  subtitle: string;
  avatar: { src: string | null; shape: "square" | "circle"; placeholderIcon: IconName };
};

type PanelProps = {
  me: SwitcherMe;
  /** Есть ли у этого кабинета страница настроек `/account`. У админа нет. */
  accountLink: boolean;
  /** Панель открыта сейчас: список перечитывается на каждом открытии. */
  open: boolean;
  onClose: () => void;
  /**
   * Без имени и портрета наверху: их уже показала шапка шторки. Остаются кнопки
   * действий над текущим аккаунтом и всё, что ниже.
   */
  headless?: boolean;
  /**
   * Ссылка «Что нового» внизу панели: адрес страницы и чей это кабинет
   * (`lib/changelog.ts`). Не задано: ссылки нет.
   */
  whatsNew?: WhatsNewLink;
};

export type WhatsNewLink = { href: string; audience: TourAudience; features?: TourFeatures };

/**
 * Точка у «Что нового»: есть запись свежее той, до которой страницу читали.
 * Считается по устройству (`lib/tour-progress.ts`), после гидрации: на
 * сервере хранилища нет, и первый кадр всегда без точки.
 */
function useWhatsNewUnread(link: WhatsNewLink | undefined): boolean {
  const [unread, setUnread] = useState(false);
  useEffect(() => {
    if (!link) return;
    const latest = latestChangelogDate(link.audience, undefined, link.features);
    const readUntil = whatsNewReadUntil();
    setUnread(latest !== null && (readUntil === null || readUntil < latest));
  }, [link]);
  return unread;
}

function currentPath(): string {
  return window.location.pathname + window.location.search;
}

function useSavedAccounts(open: boolean) {
  const [accounts, setAccounts] = useState<SavedAccount[] | null>(null);
  const [failed, setFailed] = useState<"offline" | "unavailable" | null>(null);

  const load = useCallback(async () => {
    const answer = await fetchAccounts();
    if (Array.isArray(answer)) {
      setFailed(null);
      setAccounts(answer);
    } else {
      setFailed(answer);
    }
  }, []);

  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  return { accounts, failed, reload: load, setAccounts };
}

/**
 * Вопрос перед «Убрать с устройства». Один на переключатель и страницу входа.
 *
 * Спрашиваем, потому что шаг обратно дорогой: сессию сервер отзывает, и
 * вернуться в аккаунт можно только паролем, а его помнят не все. Сам аккаунт
 * при этом цел, и это надо сказать прямо: «убрать» рядом с именем компании
 * читается как «удалить компанию».
 */
export function forgetQuestion(account: SavedAccount) {
  return {
    title: `Убрать ${account.name} с этого устройства?`,
    message: account.expired
      ? "Аккаунт пропадёт из списка. Сам аккаунт и его данные останутся."
      : "Чтобы вернуться в него, понадобится снова ввести логин и пароль. Сам аккаунт и его данные останутся.",
    confirmLabel: "Убрать",
    cancelLabel: "Оставить",
    danger: true,
    icon: "logout",
  };
}

/*
 * Кнопки действий над текущим аккаунтом — одного веса и одной ширины.
 * Раньше «Выйти» была голым серым текстом рядом с «Настройками» в рамке и
 * читалась как подпись, а не как кнопка; обе к тому же стояли в колонке имени,
 * сдвинутые на ширину логотипа. Теперь это ряд на всю ширину панели под шапкой.
 */
const ACTION_BTN =
  "group inline-flex h-9 items-center justify-center gap-2 rounded-lg border border-gray-200 bg-white text-[13px] font-semibold text-neutral-text transition-[background-color,color,border-color,scale] duration-fast ease-settle active:scale-[0.98]";

function AccountPanel({ me, accountLink, open, onClose, headless = false, whatsNew }: PanelProps) {
  const showToast = useToast();
  const whatsNewUnread = useWhatsNewUnread(whatsNew);
  const confirm = useConfirm();
  const { accounts, failed, reload, setAccounts } = useSavedAccounts(open);
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) setError(null);
  }, [open]);

  const others = (accounts ?? []).filter((account) => !account.current);
  // Устройство помнит не больше шести аккаунтов. Седьмой вытолкнул бы самый
  // давний, и человек узнал бы об этом, только не найдя его в списке.
  const full = (accounts?.length ?? 0) >= MAX_ACCOUNTS;

  const pick = async (account: SavedAccount) => {
    setError(null);
    // Сначала вопрос про несохранённое: после ответа сервера куки уже чужие,
    // и «Остаться» было бы некуда. Панель перед вопросом закрывается: она
    // стоит выше шторок (`--z-nav-menu`), и шторка с вопросом легла бы под неё.
    if (isLeaveGuarded()) {
      onClose();
      if (!(await confirmLeaveHere())) return;
    }
    if (account.expired) {
      window.location.href = reloginHref(account.login, currentPath());
      return;
    }
    setBusy(account.user_id);
    const result = await switchAccount(account.user_id);
    if (result.ok) return; // страница уже уходит, строку не отпускаем
    setBusy(null);
    if (result.reason === "expired") {
      window.location.href = reloginHref(account.login, currentPath());
      return;
    }
    setError(result.message);
    if (result.reason === "gone") void reload();
  };

  const forget = async (account: SavedAccount) => {
    // Выпадающая панель стоит выше шторок (`--z-nav-menu`), и вопрос лёг бы под
    // неё: её закрываем. Шторка на телефоне остаётся, вопрос встаёт поверх.
    if (!headless) onClose();
    if (!(await confirm(forgetQuestion(account)))) return;
    // Строка уходит сразу: ответ сервера тут почти всегда «да», а ждать его
    // с крестиком под пальцем значит нажать второй раз.
    setAccounts((list) => list?.filter((item) => item.user_id !== account.user_id) ?? list);
    if (await forgetAccount(account.user_id)) {
      showToast(`${account.name}: вход убран с этого устройства`);
    } else {
      showToast("Не получилось убрать вход. Попробуйте ещё раз", "error");
      void reload();
    }
  };

  const actions = (
    <div className={`grid gap-2 px-2.5 pb-2 ${accountLink ? "grid-cols-2" : "grid-cols-1"}`}>
      {accountLink ? (
        <NavLink
          href="/account"
          onClick={onClose}
          data-tour="account-settings"
          className={`${ACTION_BTN} hover:bg-gray-50`}
        >
          <Icon name="manage_accounts" className="text-[18px] text-neutral-text-secondary" />
          Настройки
        </NavLink>
      ) : null}
      <button
        type="button"
        data-tour="logout"
        onClick={() => void logoutAndLeave()}
        className={`${ACTION_BTN} hover:border-red-200 hover:bg-red-50 hover:text-red-600`}
      >
        <Icon
          name="logout"
          className="text-[18px] text-neutral-text-secondary transition-colors group-hover:text-red-600"
        />
        Выйти
      </button>
    </div>
  );

  return (
    <div className="flex flex-col gap-0.5">
      {headless ? null : (
        <div className="flex items-center gap-3 px-2.5 pb-3 pt-2.5">
          <AccountAvatar
            src={me.avatar.src}
            shape={me.avatar.shape}
            size="lg"
            placeholder={me.avatar.placeholderIcon}
          />
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <span className="truncate text-[15px] font-bold leading-tight text-neutral-text">
              {me.title}
            </span>
            <span className="truncate text-xs leading-tight text-neutral-text-secondary">
              {me.subtitle}
            </span>
          </div>
        </div>
      )}
      {actions}

      {others.length > 0 || (accounts === null && !failed) ? (
        <>
          <div className="mx-0.5 my-1 h-px bg-gray-100" />
          <p className="px-2.5 pb-0.5 pt-1.5 text-[11px] font-bold uppercase tracking-wider text-neutral-text-secondary">
            Другие аккаунты на этом устройстве
          </p>
        </>
      ) : null}

      {others.map((account) => (
        <AccountRow
          key={account.user_id}
          account={account}
          busy={busy === account.user_id}
          disabled={busy !== null}
          onPick={() => void pick(account)}
          onForget={() => void forget(account)}
        />
      ))}

      {accounts === null && !failed ? (
        // Место под соседей держим, пока список едет: иначе кнопки ниже
        // прыгнут ровно под курсором.
        <div className="flex items-center gap-3 px-2.5 py-2" aria-hidden="true">
          <span className="size-9 shrink-0 animate-pulse rounded-full bg-gray-100" />
          <span className="h-3 w-32 animate-pulse rounded bg-gray-100" />
        </div>
      ) : null}

      {error ? (
        <p role="alert" className="mx-2.5 mt-1 rounded-lg bg-error-bg px-3 py-2 text-xs text-error-text">
          {error}
        </p>
      ) : failed && accounts === null ? (
        <div className="mx-2.5 mt-1 flex items-center gap-2 text-xs text-neutral-text-secondary">
          <span className="min-w-0 flex-1">
            {failed === "offline"
              ? "Нет связи с сервером. Другие аккаунты не загрузились."
              : "Другие аккаунты сейчас не загрузились."}
          </span>
          <button
            type="button"
            onClick={() => void reload()}
            className="shrink-0 rounded-md px-2 py-1 font-semibold text-primary transition-colors hover:bg-primary/[0.06]"
          >
            Повторить
          </button>
        </div>
      ) : null}

      {full ? null : (
        <>
          <div className="mx-0.5 my-1 h-px bg-gray-100" />
          {/* Обычная ссылка, а не переход роутером: страница входа — другая
              половина сайта со своей оболочкой, и открываться ей лучше с
              чистого документа. Несохранённое на форме спросит общая защита:
              она ловит нажатия по любым ссылкам. */}
          <a
            href={addAccountHref("/")}
            data-tour="add-account"
            // Адрес возврата ставится до нажатия, а не в нём: защита
            // несохранённого слушает клики раньше React, на погружении, и
            // прочитала бы адрес, собранный ещё на сервере. `onFocus` — для
            // Enter с клавиатуры, где указателя нет.
            onPointerDown={(event) => {
              event.currentTarget.href = addAccountHref(currentPath());
            }}
            onFocus={(event) => {
              event.currentTarget.href = addAccountHref(currentPath());
            }}
            className="flex items-center gap-3 rounded-xl px-2.5 py-2 transition-[background-color,scale] duration-fast ease-settle hover:bg-primary/[0.06] active:scale-[0.98]"
          >
            <span className="flex size-9 shrink-0 items-center justify-center rounded-full border border-dashed border-primary/40 bg-primary/[0.04] text-primary">
              <Icon name="person_add" className="text-[20px]" />
            </span>
            <span className="flex min-w-0 flex-col">
              <span className="text-sm font-semibold leading-tight text-primary">Добавить аккаунт</span>
              {/* Снимает главный страх: что текущий вход пропадёт. */}
              <span className="mt-0.5 text-xs leading-tight text-neutral-text-secondary">
                {others.length > 0 ? "Этот останется на устройстве" : "Войти во второй, не выходя из этого"}
              </span>
            </span>
          </a>
        </>
      )}

      {whatsNew ? (
        <>
          <div className="mx-0.5 my-1 h-px bg-gray-100" />
          {/* Что изменилось в кабинете и где это теперь. Здесь, а не в меню
              разделов: это не раздел, а справка, и нужна она не каждый день.
              Точка гаснет, когда страницу открыли. */}
          <NavLink
            href={whatsNew.href}
            onClick={onClose}
            data-tour="whats-new"
            className="flex items-center gap-3 rounded-xl px-2.5 py-2 transition-[background-color,scale] duration-fast ease-settle hover:bg-gray-50 active:scale-[0.98]"
          >
            <span className="relative flex size-9 shrink-0 items-center justify-center rounded-full bg-gray-100 text-neutral-text-secondary">
              <Icon name="star_shine" className="text-[20px]" />
              {whatsNewUnread ? (
                <span className="absolute -right-0.5 -top-0.5 size-2.5 rounded-full bg-primary ring-2 ring-white" />
              ) : null}
            </span>
            <span className="flex min-w-0 flex-col">
              <span className="text-sm font-semibold leading-tight text-neutral-text">Что нового</span>
              <span className="mt-0.5 text-xs leading-tight text-neutral-text-secondary">
                {whatsNewUnread ? "Есть обновления, которых вы не видели" : "Что изменилось в кабинете"}
              </span>
            </span>
          </NavLink>
        </>
      ) : null}
    </div>
  );
}

/** Зазор между шапкой и панелью и от панели до края окна. */
const GAP = 8;

/**
 * Шапка сайдбара: кнопка, под которой всплывает панель.
 *
 * Панель уходит порталом в `<body>` и ставится по замеру шапки: сайдбар
 * прокручивается (`overflow-y-auto`), и всё, что выходит за его край, он бы
 * обрезал, а свёрнутый в иконки он уже самой панели в четыре раза. Развёрнутому
 * сайдбару панель встаёт под шапкой, свёрнутому — сбоку от неё.
 */
export function SidebarAccountButton({
  me,
  accountLink,
  iconsOnly,
  labelClass,
  whatsNew,
}: {
  me: SwitcherMe;
  accountLink: boolean;
  iconsOnly: boolean;
  /** Классы подписи из каркаса: сворачивается с сайдбаром одним переходом. */
  labelClass: string;
  whatsNew?: WhatsNewLink;
}) {
  const [open, setOpen] = useState(false);
  const [place, setPlace] = useState<React.CSSProperties | null>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  const measure = useCallback(() => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (!rect) return;
    const beside = rect.width < 120;
    setPlace(
      beside
        ? { left: rect.right + GAP, top: Math.max(GAP, rect.top) }
        : { left: rect.left, top: rect.bottom + GAP },
    );
  }, []);

  useLayoutEffect(() => {
    if (!open) return;
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [open, measure]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (panelRef.current?.contains(target) || triggerRef.current?.contains(target)) return;
      // Нажатие по шторке, открытой из панели (вопрос про несохранённое),
      // панель не закрывает: иначе ответ «Покинуть» уходил бы в пустоту.
      if ((target as Element).closest?.('[role="dialog"]')) return;
      setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      triggerRef.current?.focus();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const avatarShape = me.avatar.shape === "circle" ? "rounded-full" : "rounded-xl";

  return (
    <>
      {/* Справа на телефоне запас под крестик «Закрыть меню», который каркас
          кладёт в угол сайдбара поверх шапки: иначе он лёг бы на стрелку. */}
      <button
        ref={triggerRef}
        type="button"
        data-tour="account-button"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="menu"
        aria-expanded={open}
        title={iconsOnly ? `${me.title}: сменить аккаунт` : undefined}
        className={`group relative flex w-full items-center rounded-xl text-left transition-[padding,background-color] duration-slow ${
          iconsOnly ? "px-1 py-1" : "px-2 py-1.5 pr-12 md:pr-2"
        } ${open ? "bg-gray-100" : "hover:bg-gray-100"}`}
      >
        <span className="relative shrink-0">
          <span
            className={`flex ${
              iconsOnly ? "size-10" : "size-12"
            } items-center justify-center overflow-hidden border border-gray-100 bg-white shadow-xs transition-[width,height] duration-slow ${avatarShape}`}
          >
            {me.avatar.src ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={me.avatar.src}
                alt=""
                className={`size-full object-cover ${
                  me.avatar.shape === "square" ? "object-contain p-1" : ""
                }`}
              />
            ) : (
              <Icon name={me.avatar.placeholderIcon} className="text-[28px] text-gray-400" />
            )}
          </span>
          {/* Свёрнутому сайдбару стрелку ставить некуда, кроме угла портрета:
              без неё логотип — картинка, а не кнопка. */}
          <span
            className={`absolute -bottom-1 -right-1 flex size-4 items-center justify-center rounded-full border border-gray-200 bg-white text-neutral-text-secondary transition-opacity duration-slow ${
              iconsOnly ? "opacity-100" : "opacity-0"
            }`}
            aria-hidden="true"
          >
            <Icon name="unfold_more" className="text-[12px]" />
          </span>
        </span>
        <span className={`flex flex-col gap-0.5 ${labelClass}`}>
          <span className="truncate text-base font-bold leading-normal text-neutral-text">
            {me.title}
          </span>
          <span className="truncate text-xs leading-normal text-neutral-text-secondary">
            {me.subtitle}
          </span>
        </span>
        <span
          className={`ml-auto shrink-0 overflow-hidden transition-[max-width,opacity] duration-slow ${
            iconsOnly ? "max-w-0 opacity-0" : "max-w-[2rem] opacity-100"
          }`}
        >
          <Icon
            name="unfold_more"
            className={`block text-xl transition-colors ${
              open ? "text-neutral-text" : "text-neutral-text-secondary group-hover:text-neutral-text"
            }`}
          />
        </span>
      </button>

      {mounted
        ? createPortal(
            <div
              ref={panelRef}
              role="menu"
              aria-label="Аккаунты"
              data-tour="account-panel"
              aria-hidden={!open}
              inert={!open}
              style={place ?? undefined}
              className={`fixed z-[var(--z-nav-menu)] w-[21.5rem] max-w-[calc(100vw-1rem)] origin-top-left rounded-2xl border border-gray-200 bg-white p-2 shadow-[0_12px_40px_rgba(17,20,24,0.16),0_2px_8px_rgba(17,20,24,0.06)] transition-[opacity,translate,scale] duration-base ease-settle ${
                open
                  ? "translate-y-0 scale-100 opacity-100"
                  : "pointer-events-none -translate-y-1 scale-[0.98] opacity-0"
              } ${place ? "" : "invisible"}`}
            >
              <AccountPanel
                me={me}
                accountLink={accountLink}
                open={open}
                onClose={() => setOpen(false)}
                whatsNew={whatsNew}
              />
            </div>,
            document.body,
          )
        : null}
    </>
  );
}

/**
 * Карточка аккаунта в ящике «Ещё» и шторка с той же панелью.
 *
 * Шапки сайдбара на телефоне нет, поэтому переключатель живёт здесь: одна
 * широкая карточка с лицом аккаунта на месте прежних плиток «Аккаунт» и
 * «Выйти». Обе они теперь внутри панели.
 */
export function DrawerAccountCard({
  me,
  accountLink,
  sheet,
  whatsNew,
}: {
  me: SwitcherMe;
  accountLink: boolean;
  whatsNew?: WhatsNewLink;
  /**
   * Шторкой управляет нижняя панель: открывая её, она убирает ящик (две
   * поверхности разом — это спор), а её «Ещё» закрывает шторку.
   */
  sheet: AccountSheet;
}) {
  const { open, onOpen, onClose: close } = sheet;
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  return (
    <>
      <button
        type="button"
        data-tour="account-card"
        onClick={onOpen}
        className="relative col-span-2 flex items-center gap-3 rounded-xl border border-gray-200 p-3 text-left transition-[background-color,scale] duration-fast ease-settle active:scale-[0.98]"
      >
        <AccountAvatar
          src={me.avatar.src}
          shape={me.avatar.shape}
          placeholder={me.avatar.placeholderIcon}
        />
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="truncate text-[13px] font-bold leading-tight text-neutral-text">
            {me.title}
          </span>
          <span className="mt-0.5 truncate text-xs leading-tight text-neutral-text-secondary">
            Сменить аккаунт
          </span>
        </span>
        <Icon name="unfold_more" className="shrink-0 text-[22px] text-neutral-text-secondary" />
      </button>

      {/* Порталом: карточка живёт в ящике, а ящик стоит под `transform` и в
          слое с `pointer-events-none`. `fixed` внутри трансформации меряется
          от неё, а не от окна, и шторка уехала бы вместе с ящиком за край и
          не принимала бы нажатий.

          `underNav`: шторка — продолжение ящика «Ещё», и нижняя панель, как и
          над ящиком, остаётся над ней, а не пропадает под затемнением. */}
      {mounted
        ? createPortal(
            <BottomSheet open={open} onClose={close} title={me.title} subtitle={me.subtitle} underNav>
              <AccountPanel
                me={me}
                accountLink={accountLink}
                open={open}
                onClose={close}
                headless
                whatsNew={whatsNew}
              />
            </BottomSheet>,
            document.body,
          )
        : null}
    </>
  );
}
