"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Icon, type IconName } from "@/components/icons";

import {
  SERVER_UNAVAILABLE_MSG,
  authRequest,
  extractError,
  extractRateLimitMsg,
  fetchCurrentUser,
  homePathFor,
  redirectAfterAuth,
  safeNextPath,
} from "@/lib/auth-client";

import { AccountRow } from "@/components/accounts/AccountRow";
import { forgetQuestion } from "@/components/cabinet/AccountSwitcher";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { CapWidget, type CapElement } from "@/components/site/CapWidget";
import {
  ERROR_CLASS,
  ICON_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  SUBMIT_CLASS,
  TOGGLE_CLASS,
} from "@/components/site/auth-form";
import {
  MAX_ACCOUNTS,
  fetchAccounts,
  forgetAccount,
  switchAccount,
  type SavedAccount,
} from "@/lib/accounts";
import { trackEvent } from "@/lib/umami";

/**
 * Вход и регистрация — порт static/js/login.js на React.
 *
 * Что здесь важно сохранить в неприкосновенности:
 *
 * 1. Форма не показывается, пока идёт проверка сессии. Иначе уже вошедший видит
 *    «Вход» и решает, что его разлогинило, а кто-то успевает начать печатать
 *    логин ровно перед редиректом.
 * 2. Переходы после входа — сменой адреса, а не роутером: документ грузится
 *    заново, и из вкладки уходит всё, что собралось до входа, включая кэш
 *    роутера со страницами, отрисованными для гостя.
 * 3. Ошибка в форме сбрасывает капчу: токен одноразовый, и вторая попытка со
 *    старым токеном заведомо провалится, а человек этого не поймёт.
 *
 * Запомненные аккаунты (NEC-584, `lib/accounts.ts`) меняют страницу в двух
 * местах:
 *
 * - **Гость, в браузере которого уже входили**, видит сперва выбор аккаунта, а
 *   не пустую форму: одно нажатие вместо логина, пароля и капчи. Форма — за
 *   кнопкой «Войти в другой аккаунт». Истёкший вход открывает форму с его
 *   логином и курсором в пароле.
 * - **`?add=1` — «Добавить аккаунт» из кабинета.** Вошедшего отсюда не уводят,
 *   а показывают форму с «Вернуться в …»: человек мог передумать. Вход уходит с
 *   `keep_current`, и api-server откладывает текущую сессию, а не бросает её.
 *   Регистрация здесь тоже есть, и подтверждение почты уходит с тем же
 *   `keep_current`: без него новая пара легла бы поверх текущей, и прежний
 *   аккаунт пропал бы с устройства молча.
 * - **Вошедший со ссылкой-приглашением** (`?invite_code=…`, `?tab=register`)
 *   попадает в тот же режим добавления, а не в кабинет: ссылку ему прислали,
 *   чтобы завести ещё один аккаунт, и выходить ради этого из своего незачем.
 */

/**
 * Чем кончилась попытка входа или регистрации — событием в Umami.
 *
 * `/login` — самая посещаемая страница сайта и вторая по уходам, а почему с неё
 * уходят, не видно нигде: сервер знает про отказ, но не знает, что человек
 * нажал кнопку, не дождавшись капчи. Причина — одно из пяти слов, а не текст
 * ошибки: в тексте бывает почта. Ни логин, ни почта сюда не попадают.
 */
type AuthFailure = "captcha_missing" | "rejected" | "rate_limit" | "server" | "network";

function trackAuth(
  event: "login_failed" | "register_failed" | "register_code_failed",
  reason: AuthFailure,
  status?: number,
): void {
  trackEvent(event, status === undefined ? { reason } : { reason, status });
}

const TAB_ACTIVE = "border-primary text-primary";
const TAB_IDLE =
  "border-transparent text-neutral-text-secondary hover:text-neutral-text dark:text-gray-400 dark:hover:text-white";

type InviteLabel = { icon: IconName; title: string; desc: string };

const INVITE_LABELS: Record<"company" | "expert" | "master", InviteLabel> = {
  company: {
    icon: "storefront",
    title: "Вы регистрируетесь как Компания",
    desc: "Магазин, строительный поставщик или продавец материалов — плитки, сантехники, отделочных и других товаров.",
  },
  expert: {
    icon: "architecture",
    title: "Вы регистрируетесь как Эксперт",
    desc: "Специалист интеллектуального профиля: дизайнер интерьеров, архитектор, проектировщик, визуализатор и т.п.",
  },
  master: {
    icon: "construction",
    title: "Вы регистрируетесь как Мастер",
    desc: "Рабочий специалист: сантехник, электрик, плиточник, штукатур, маляр и т.п.",
  },
};

function resolveInviteLabel(data: {
  target_type?: string;
  role?: string;
}): InviteLabel | null {
  if (data.target_type === "company") return INVITE_LABELS.company;
  if (data.target_type === "master") return INVITE_LABELS.master;
  if (data.target_type === "specialist") {
    return (data.role || "").toLowerCase() === "master" ? INVITE_LABELS.master : INVITE_LABELS.expert;
  }
  return null;
}

/** Под заголовком в режиме «Добавить аккаунт»: что будет с прежним входом. */
function AddingNote({ name, full }: { name: string | null; full: boolean }) {
  return (
    <>
      <p className="text-sm text-neutral-text-secondary dark:text-gray-400">
        {name ? `${name} останется на этом устройстве.` : "Текущий аккаунт останется на этом устройстве."}{" "}
        Переключаться можно в меню «Аккаунт».
      </p>
      {full ? (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          Устройство помнит не больше {MAX_ACCOUNTS} аккаунтов: самый давний вход с него уйдёт.
        </p>
      ) : null}
    </>
  );
}

export function LoginClient({ capEndpoint }: { capEndpoint: string | null }) {
  // Пока не известно, гость перед нами или нет, форма скрыта за плашкой.
  const [checking, setChecking] = useState(true);
  const [tab, setTab] = useState<"login" | "register">("login");

  // ── Запомненные аккаунты ──
  // Кто уже входил в этом браузере, кроме текущего.
  const [saved, setSaved] = useState<SavedAccount[]>([]);
  // Показывать выбор аккаунта вместо формы.
  const [choosing, setChoosing] = useState(false);
  const [choosingCompany, setChoosingCompany] = useState(false);
  // «Добавить аккаунт»: откуда пришли и как зовут аккаунт, в который вернуться.
  // `full` — устройство помнит уже шесть: новый вход вытолкнет самый давний.
  const [adding, setAdding] = useState<{
    back: string;
    name: string | null;
    full: boolean;
  } | null>(null);
  const [switching, setSwitching] = useState<number | null>(null);
  const [chooseError, setChooseError] = useState<string | null>(null);
  const passwordRef = useRef<HTMLInputElement | null>(null);
  const confirm = useConfirm();

  // ── Вход ──
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loginError, setLoginError] = useState<string | null>(null);
  const [loginBusy, setLoginBusy] = useState(false);
  const capRef = useRef<CapElement | null>(null);
  const [capToken, setCapToken] = useState<string | null>(null);

  // ── Регистрация, шаг 1 ──
  const [email, setEmail] = useState("");
  const [regPassword, setRegPassword] = useState("");
  const [regPasswordConfirm, setRegPasswordConfirm] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [inviteLabel, setInviteLabel] = useState<InviteLabel | null>(null);
  const [agreeTerms, setAgreeTerms] = useState(false);
  const [agreePersonalData, setAgreePersonalData] = useState(false);
  const [showRegPassword, setShowRegPassword] = useState(false);
  const [registerError, setRegisterError] = useState<string | null>(null);
  const [registerBusy, setRegisterBusy] = useState(false);
  const capRegRef = useRef<CapElement | null>(null);
  const [capTokenReg, setCapTokenReg] = useState<string | null>(null);

  // ── Регистрация, шаг 2 (подтверждение почты кодом) ──
  const [pendingReg, setPendingReg] = useState<{
    email: string;
    password: string;
    inviteCode: string;
  } | null>(null);
  const [code, setCode] = useState("");
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [resendLeft, setResendLeft] = useState(0);
  const codeInputRef = useRef<HTMLInputElement | null>(null);

  // ── Проверка сессии: уже вошедшего уводим, не показывая форму ──
  // Список аккаунтов спрашивается вместе с ней, а не после: иначе гость
  // сперва видел бы форму, а через полсекунды она сменялась бы выбором.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const params = new URLSearchParams(window.location.search);
      const chooseCompany = params.get("choose") === "company" && Boolean(safeNextPath());
      // Пришли регистрироваться: по ссылке-приглашению или на вкладку прямо.
      const toRegister = Boolean(params.get("invite_code")) || params.get("tab") === "register";
      const addMode = params.get("add") === "1" || toRegister;
      const [user, accounts] = await Promise.all([fetchCurrentUser(), fetchAccounts()]);
      if (cancelled) return;
      if (user && !addMode && !chooseCompany) {
        window.location.href = safeNextPath() || homePathFor(user);
        return; // редирект — плашку ожидания оставляем, форму не показываем
      }
      // Список не пришёл — страница та же, что без запомненных входов:
      // форма входа работает и без него.
      const list = Array.isArray(accounts) ? accounts : [];
      const others = list.filter(
        (account) => !account.current && (!chooseCompany || account.user_type === "company"),
      );
      setChoosingCompany(chooseCompany);
      setSaved(others);
      // Добавлять есть к чему, только если сессия жива. Истекла по дороге —
      // это обычный вход, и откладывать нечего.
      if (addMode && user) {
        setAdding({
          back: safeNextPath("back") || homePathFor(user),
          name: list.find((account) => account.current)?.name ?? null,
          full: list.length >= MAX_ACCOUNTS,
        });
      }
      const login = params.get("login");
      if (login) setUsername(login);
      else if (!addMode && others.length > 0) setChoosing(true);
      setChecking(false);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Логин подставлен (истёкший запомненный вход) — остаётся пароль, туда и
  // курсор. Эффектом, а не `autoFocus`: поле стоит в разметке и до этого.
  const prefilled = useRef(false);
  useEffect(() => {
    if (checking || choosing || prefilled.current || !username) return;
    prefilled.current = true;
    passwordRef.current?.focus();
  }, [checking, choosing, username]);

  async function pickSaved(account: SavedAccount) {
    setChooseError(null);
    if (account.expired) {
      setUsername(account.login ?? "");
      setPassword("");
      setChoosing(false);
      prefilled.current = false;
      return;
    }
    setSwitching(account.user_id);
    const result = await switchAccount(account.user_id);
    if (result.ok) return; // страница уже уходит
    setSwitching(null);
    if (result.reason === "expired") {
      setUsername(account.login ?? "");
      setChoosing(false);
      prefilled.current = false;
      return;
    }
    setChooseError(result.message);
    if (result.reason === "gone") {
      setSaved((list) => list.filter((item) => item.user_id !== account.user_id));
    }
  }

  async function forgetSaved(account: SavedAccount) {
    if (!(await confirm(forgetQuestion(account)))) return;
    const rest = saved.filter((item) => item.user_id !== account.user_id);
    setSaved(rest);
    if (rest.length === 0) setChoosing(false);
    await forgetAccount(account.user_id);
  }

  // ── Автоподстановка из URL: ?invite_code=… и ?tab=register ──
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const invite = params.get("invite_code");
    if (invite) {
      setInviteCode(invite);
      setTab("register");
    } else if (params.get("tab") === "register") {
      setTab("register");
    }
  }, []);

  // Подсказка по коду: кем именно приглашён. Задержка — чтобы не дёргать сервер
  // на каждую букву; девять символов — длина кода, короче проверять нечего.
  useEffect(() => {
    const value = inviteCode.trim();
    if (value.length < 9) {
      setInviteLabel(null);
      return;
    }
    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const res = await fetch(
          `${window.location.origin}/api/auth/invite/${encodeURIComponent(value)}`,
          { credentials: "include" },
        );
        if (!res.ok) throw new Error("invite lookup failed");
        const data = (await res.json()) as { target_type?: string; role?: string };
        if (!cancelled) setInviteLabel(resolveInviteLabel(data));
      } catch {
        if (!cancelled) setInviteLabel(null);
      }
    }, 500);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [inviteCode]);

  // Кнопка повторной отправки доступна не сразу — даём 60 секунд кулдауна.
  useEffect(() => {
    if (resendLeft <= 0) return;
    const timer = setTimeout(() => setResendLeft((left) => left - 1), 1000);
    return () => clearTimeout(timer);
  }, [resendLeft]);

  const failLogin = useCallback((message: string) => {
    setLoginError(message);
    // Токен капчи одноразовый: после неудачи он уже потрачен.
    setCapToken(null);
    capRef.current?.reset?.();
  }, []);

  const failRegister = useCallback((message: string) => {
    setRegisterError(message);
    setCapTokenReg(null);
    capRegRef.current?.reset?.();
  }, []);

  // ── Вход ──
  async function submitLogin() {
    setLoginError(null);

    const login = username.trim();
    if (!login || !password) {
      failLogin("Заполните все поля");
      return;
    }
    if (capEndpoint && !capToken) {
      trackAuth("login_failed", "captcha_missing");
      failLogin("Пожалуйста, пройдите проверку CAPTCHA");
      return;
    }

    setLoginBusy(true);
    try {
      const res = await authRequest("/api/auth", {
        username: login,
        password,
        ...(capToken ? { cap_token: capToken } : {}),
        ...(adding ? { keep_current: true } : {}),
      });

      if (res.status >= 500) {
        trackAuth("login_failed", "server", res.status);
        failLogin(SERVER_UNAVAILABLE_MSG);
        return;
      }
      if (res.status === 429) {
        trackAuth("login_failed", "rate_limit", res.status);
        failLogin(await extractRateLimitMsg(res));
        return;
      }
      if (res.ok) {
        trackEvent("login_succeeded");
        await redirectAfterAuth();
        return; // страница уже уходит — кнопку не оживляем
      }
      trackAuth("login_failed", "rejected", res.status);
      const data = await res.json().catch(() => null);
      failLogin(extractError(data, "Неверный логин или пароль"));
    } catch {
      // Сетевая ошибка, прерывание по таймауту (AbortError) или сервер молчит
      trackAuth("login_failed", "network");
      failLogin(SERVER_UNAVAILABLE_MSG);
    } finally {
      setLoginBusy(false);
    }
  }

  // ── Регистрация, шаг 1: аккаунт ещё не создаётся, сервер шлёт код на почту ──
  async function submitRegister() {
    setRegisterError(null);

    const mail = email.trim();
    const invite = inviteCode.trim();

    if (!mail || !regPassword || !regPasswordConfirm) {
      failRegister("Заполните все поля");
      return;
    }
    if (!invite) {
      failRegister("Введите инвайт-код");
      return;
    }
    if (regPassword !== regPasswordConfirm) {
      failRegister("Пароли не совпадают");
      return;
    }
    if (!agreeTerms) {
      failRegister("Необходимо принять Пользовательское соглашение");
      return;
    }
    if (!agreePersonalData) {
      failRegister("Необходимо дать согласие на обработку персональных данных");
      return;
    }
    if (capEndpoint && !capTokenReg) {
      trackAuth("register_failed", "captcha_missing");
      failRegister("Пожалуйста, пройдите проверку CAPTCHA");
      return;
    }

    setRegisterBusy(true);
    try {
      const res = await authRequest("/api/auth/register/request", {
        email: mail,
        password: regPassword,
        invite_code: invite,
        ...(capTokenReg ? { cap_token: capTokenReg } : {}),
      });

      if (res.status >= 500) {
        trackAuth("register_failed", "server", res.status);
        failRegister(SERVER_UNAVAILABLE_MSG);
        return;
      }
      if (res.status === 429) {
        trackAuth("register_failed", "rate_limit", res.status);
        failRegister(await extractRateLimitMsg(res));
        return;
      }
      if (res.ok) {
        trackEvent("register_requested");
        setPendingReg({ email: mail, password: regPassword, inviteCode: invite });
        setCode("");
        setConfirmError(null);
        setResendLeft(60);
        return;
      }
      trackAuth("register_failed", "rejected", res.status);
      const data = await res.json().catch(() => null);
      failRegister(extractError(data, "Ошибка регистрации"));
    } catch {
      trackAuth("register_failed", "network");
      failRegister(SERVER_UNAVAILABLE_MSG);
    } finally {
      setRegisterBusy(false);
    }
  }

  // Поле кода получает фокус, когда шаг сменился, — иначе после письма надо
  // ещё попасть по нему пальцем.
  useEffect(() => {
    if (pendingReg) codeInputRef.current?.focus();
  }, [pendingReg]);

  // ── Регистрация, шаг 2: подтверждение кода → создание аккаунта и вход ──
  async function submitConfirm() {
    setConfirmError(null);
    if (!pendingReg) return;

    if (!/^\d{6}$/.test(code.trim())) {
      setConfirmError("Введите 6-значный код из письма");
      return;
    }

    setConfirmBusy(true);
    try {
      const res = await authRequest("/api/auth/register/confirm", {
        email: pendingReg.email,
        code: code.trim(),
        ...(adding ? { keep_current: true } : {}),
      });

      if (res.status >= 500) {
        setConfirmError(SERVER_UNAVAILABLE_MSG);
        return;
      }
      if (res.status === 429) {
        setConfirmError(await extractRateLimitMsg(res));
        return;
      }
      if (res.ok) {
        trackEvent("register_confirmed");
        await redirectAfterAuth();
        return;
      }
      trackAuth("register_code_failed", "rejected", res.status);
      const data = await res.json().catch(() => null);
      setConfirmError(extractError(data, "Неверный код"));
    } catch {
      setConfirmError(SERVER_UNAVAILABLE_MSG);
    } finally {
      setConfirmBusy(false);
    }
  }

  // Повторная отправка — тот же запрос шага 1, сервер перезаписывает код в Redis.
  async function resendCode() {
    if (!pendingReg) return;
    setConfirmError(null);
    setResendLeft(60);
    try {
      const res = await authRequest("/api/auth/register/request", {
        email: pendingReg.email,
        password: pendingReg.password,
        invite_code: pendingReg.inviteCode,
        ...(capTokenReg ? { cap_token: capTokenReg } : {}),
      });
      if (res.status === 429) {
        setConfirmError(await extractRateLimitMsg(res));
      } else if (!res.ok && res.status < 500) {
        const data = await res.json().catch(() => null);
        setConfirmError(extractError(data, "Не удалось отправить код повторно"));
      }
    } catch {
      setConfirmError(SERVER_UNAVAILABLE_MSG);
    }
  }

  if (checking) {
    return (
      <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-neutral-border bg-neutral-surface p-8 py-12 text-center shadow-xl dark:border-gray-700 dark:bg-[#1a2632]">
        <Icon name="progress_activity" className="animate-spin text-primary" style={{ fontSize: "44px" }} />
        <div className="flex flex-col gap-1">
          <p className="text-base font-semibold text-neutral-text dark:text-white">
            Проверка авторизации…
          </p>
          <p className="text-sm text-neutral-text-secondary dark:text-gray-400">
            Пожалуйста, подождите
          </p>
        </div>
      </div>
    );
  }

  if (choosing) {
    return (
      <div className="overflow-hidden rounded-xl border border-neutral-border bg-neutral-surface shadow-xl dark:border-gray-700 dark:bg-[#1a2632]">
        <div className="p-8 pb-6">
          <div className="mb-6 flex flex-col gap-2 text-center">
            <h1 className="text-3xl leading-tight font-black tracking-[-0.033em] text-neutral-text dark:text-white">
              {choosingCompany ? "Выберите аккаунт компании" : "Выберите аккаунт"}
            </h1>
            <p className="text-sm text-neutral-text-secondary dark:text-gray-400">
              {choosingCompany
                ? "Заявка доступна в кабинете компании. Выберите аккаунт, которому адресовано уведомление."
                : "В них уже входили на этом устройстве"}
            </p>
          </div>

          {/* Строки те же, что в переключателе кабинета: один аккаунт
              узнают по одним приметам. Фон светлый и в тёмной теме: логотипы
              компаний нарисованы под белый. */}
          <div className="flex flex-col gap-1 rounded-xl bg-white p-1.5">
            {saved.map((account) => (
              <AccountRow
                key={account.user_id}
                account={account}
                busy={switching === account.user_id}
                disabled={switching !== null}
                onPick={() => void pickSaved(account)}
                onForget={() => void forgetSaved(account)}
              />
            ))}
          </div>

          {chooseError ? (
            <div className={`${ERROR_CLASS} mt-4`} role="alert">
              <Icon name="error" className="text-[18px]" />
              <span>{chooseError}</span>
            </div>
          ) : null}

          <button
            type="button"
            onClick={() => {
              setChoosing(false);
              setChooseError(null);
            }}
            disabled={switching !== null}
            className="mt-6 flex h-12 w-full items-center justify-center gap-2 rounded-lg border border-neutral-border text-base font-semibold text-neutral-text transition-[background-color,scale] duration-base hover:bg-gray-50 active:scale-[0.98] disabled:opacity-50 dark:border-gray-600 dark:text-white dark:hover:bg-white/5"
          >
            <Icon name="person_add" className="text-[20px]" />
            Войти в другой аккаунт
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-neutral-border bg-neutral-surface shadow-xl dark:border-gray-700 dark:bg-[#1a2632]">
      {adding ? (
        // Над вкладками: главное, что нужно знать в этом режиме, — прежний
        // аккаунт никуда не денется, и вернуться в него можно сразу.
        <a
          href={adding.back}
          className="flex items-center gap-2 border-b border-neutral-border px-5 py-4 text-sm font-semibold text-primary transition-colors hover:bg-primary/5 dark:border-gray-700"
        >
          <Icon name="arrow_back" className="text-[20px]" />
          <span className="truncate">
            {adding.name ? `Вернуться в ${adding.name}` : "Вернуться в свой аккаунт"}
          </span>
        </a>
      ) : null}
      <div className="flex border-b border-neutral-border dark:border-gray-700">
        <button
          type="button"
          onClick={() => setTab("login")}
          className={`flex-1 border-b-2 py-4 text-sm font-semibold transition-all duration-base ${
            tab === "login" ? TAB_ACTIVE : TAB_IDLE
          }`}
        >
          Вход
        </button>
        <button
          type="button"
          onClick={() => setTab("register")}
          className={`flex-1 border-b-2 py-4 text-sm font-semibold transition-all duration-base ${
            tab === "register" ? TAB_ACTIVE : TAB_IDLE
          }`}
        >
          Регистрация
        </button>
      </div>

      {/* ── Вход ──
          Обе панели держим в разметке и прячем классом, а не размонтируем:
          виджет капчи — кастомный элемент со своим состоянием, и при
          размонтировании пройденная проверка теряется. Заглянуть на соседнюю
          вкладку и вернуться не должно стоить ещё одной капчи. */}
      <div className={tab === "login" ? undefined : "hidden"}>
        <div className="p-8 pb-6">
          <div className="mb-8 flex flex-col gap-2 text-center">
            <h1 className="text-3xl leading-tight font-black tracking-[-0.033em] text-neutral-text dark:text-white">
              {choosingCompany ? "Войдите в аккаунт компании" : adding ? "Добавить аккаунт" : "Вход в систему"}
            </h1>
            {adding ? <AddingNote name={adding.name} full={adding.full} /> : null}
          </div>
          <form
            className="flex flex-col gap-5"
            onSubmit={(event) => {
              event.preventDefault();
              void submitLogin();
            }}
          >
            <div className="flex flex-col gap-2">
              <label className={LABEL_CLASS} htmlFor="username">
                Логин или email
              </label>
              <div className="relative">
                <span className={ICON_CLASS}>
                  <Icon name="person" className="text-[20px]" />
                </span>
                <input
                  autoComplete="username"
                  className={`${INPUT_CLASS} pr-4 pl-11`}
                  id="username"
                  placeholder="Логин или email"
                  type="text"
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                />
              </div>
            </div>

            <div className="flex flex-col gap-2">
              <label className={LABEL_CLASS} htmlFor="password">
                Пароль
              </label>
              <div className="group relative">
                <span className={ICON_CLASS}>
                  <Icon name="lock" className="text-[20px]" />
                </span>
                <input
                  ref={passwordRef}
                  autoComplete="current-password"
                  className={`${INPUT_CLASS} pr-12 pl-11`}
                  id="password"
                  placeholder="••••••••"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
                <button
                  type="button"
                  className={TOGGLE_CLASS}
                  onClick={() => setShowPassword((visible) => !visible)}
                  aria-label={showPassword ? "Скрыть пароль" : "Показать пароль"}
                >
                  <Icon name={showPassword ? "visibility" : "visibility_off"} className="text-[20px]" />
                </button>
              </div>
              <a
                href="/forgot-password"
                className="self-end text-sm text-primary transition-colors hover:text-primary-dark"
              >
                Забыли пароль?
              </a>
            </div>

            {capEndpoint ? (
              <CapWidget
                id="cap-widget"
                endpoint={capEndpoint}
                elementRef={capRef}
                onSolve={setCapToken}
              />
            ) : null}

            {loginError ? (
              <div className={ERROR_CLASS} role="alert">
                <Icon name="error" className="text-[18px]" />
                <span>{loginError}</span>
              </div>
            ) : null}

            <button type="submit" className={SUBMIT_CLASS} disabled={loginBusy}>
              {loginBusy ? "Вход..." : "Войти"}
            </button>

            {saved.length > 0 && !adding ? (
              <button
                type="button"
                onClick={() => setChoosing(true)}
                className="text-sm text-neutral-text-secondary transition-colors hover:text-primary dark:text-gray-400"
              >
                Выбрать из сохранённых аккаунтов
              </button>
            ) : null}
          </form>
        </div>
      </div>

      {/* ── Регистрация ── */}
      <div className={tab === "register" ? undefined : "hidden"}>
        <div className="p-8 pb-6">
          <div className="mb-8 flex flex-col gap-2 text-center">
            <h1 className="text-3xl leading-tight font-black tracking-[-0.033em] text-neutral-text dark:text-white">
              {adding ? "Новый аккаунт" : "Регистрация"}
            </h1>
            {adding ? <AddingNote name={adding.name} full={adding.full} /> : null}
          </div>

          {!pendingReg ? (
            <form
              className="flex flex-col gap-5"
              onSubmit={(event) => {
                event.preventDefault();
                void submitRegister();
              }}
            >
              <div className="flex flex-col gap-2">
                <label className={LABEL_CLASS} htmlFor="reg-email">
                  Email
                </label>
                <div className="relative">
                  <span className={ICON_CLASS}>
                    <Icon name="mail" className="text-[20px]" />
                  </span>
                  <input
                    autoComplete="email"
                    className={`${INPUT_CLASS} pr-4 pl-11`}
                    id="reg-email"
                    placeholder="name@example.com"
                    type="email"
                    inputMode="email"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                  />
                </div>
              </div>

              <div className="flex flex-col gap-2">
                <label className={LABEL_CLASS} htmlFor="reg-password">
                  Пароль
                </label>
                <div className="relative">
                  <span className={ICON_CLASS}>
                    <Icon name="lock" className="text-[20px]" />
                  </span>
                  <input
                    autoComplete="new-password"
                    className={`${INPUT_CLASS} pr-12 pl-11`}
                    id="reg-password"
                    placeholder="Придумайте пароль"
                    type={showRegPassword ? "text" : "password"}
                    value={regPassword}
                    onChange={(event) => setRegPassword(event.target.value)}
                  />
                  {/* Одна кнопка на оба поля: показывать пароль в одном и прятать
                      в другом бессмысленно — сравнивают-то их глазами. */}
                  <button
                    type="button"
                    className={TOGGLE_CLASS}
                    onClick={() => setShowRegPassword((visible) => !visible)}
                    aria-label={showRegPassword ? "Скрыть пароль" : "Показать пароль"}
                  >
                    <Icon name={showRegPassword ? "visibility" : "visibility_off"} className="text-[20px]" />
                  </button>
                </div>
              </div>

              <div className="flex flex-col gap-2">
                <label className={LABEL_CLASS} htmlFor="reg-password-confirm">
                  Повтор пароля
                </label>
                <div className="relative">
                  <span className={ICON_CLASS}>
                    <Icon name="lock_reset" className="text-[20px]" />
                  </span>
                  <input
                    autoComplete="new-password"
                    className={`${INPUT_CLASS} pr-4 pl-11`}
                    id="reg-password-confirm"
                    placeholder="Повторите пароль"
                    type={showRegPassword ? "text" : "password"}
                    value={regPasswordConfirm}
                    onChange={(event) => setRegPasswordConfirm(event.target.value)}
                  />
                </div>
              </div>

              <div className="flex flex-col gap-2">
                <label className={LABEL_CLASS} htmlFor="reg-invite-code">
                  Пригласительный код
                </label>
                <div className="relative">
                  <span className={ICON_CLASS}>
                    <Icon name="key" className="text-[20px]" />
                  </span>
                  <input
                    className={`${INPUT_CLASS} pr-4 pl-11 font-mono tracking-widest`}
                    id="reg-invite-code"
                    placeholder="XXXXXXXXX"
                    type="text"
                    autoComplete="off"
                    value={inviteCode}
                    onChange={(event) => setInviteCode(event.target.value)}
                  />
                </div>
              </div>

              {inviteLabel ? (
                <div className="flex items-start gap-3 rounded-lg border border-primary/30 bg-primary/5 p-4 dark:bg-primary/10">
                  <Icon name={inviteLabel.icon} className="mt-0.5 flex-shrink-0 text-[22px] text-primary" />
                  <div>
                    <p className="text-sm font-semibold text-neutral-text dark:text-white">
                      {inviteLabel.title}
                    </p>
                    <p className="mt-0.5 text-xs leading-relaxed text-neutral-text-secondary dark:text-gray-400">
                      {inviteLabel.desc}
                    </p>
                  </div>
                </div>
              ) : null}

              {capEndpoint ? (
                <CapWidget
                  id="cap-widget-reg"
                  endpoint={capEndpoint}
                  elementRef={capRegRef}
                  onSolve={setCapTokenReg}
                />
              ) : null}

              <label
                className="group flex cursor-pointer items-start gap-3 select-none"
                htmlFor="reg-agree-terms"
              >
                <input
                  type="checkbox"
                  id="reg-agree-terms"
                  name="agree_terms"
                  className="mt-0.5 h-[18px] w-[18px] flex-shrink-0 cursor-pointer rounded border-neutral-border text-primary transition-colors focus:ring-primary/50"
                  checked={agreeTerms}
                  onChange={(event) => setAgreeTerms(event.target.checked)}
                />
                <span className="text-[13px] leading-[1.5] text-neutral-text-secondary dark:text-gray-400">
                  Я принимаю{" "}
                  <a href="/terms" target="_blank" className="text-primary hover:underline">
                    Пользовательское соглашение
                  </a>
                </span>
              </label>

              <label
                className="group flex cursor-pointer items-start gap-3 select-none"
                htmlFor="reg-agree-personal-data"
              >
                <input
                  type="checkbox"
                  id="reg-agree-personal-data"
                  name="agree_personal_data"
                  className="mt-0.5 h-[18px] w-[18px] flex-shrink-0 cursor-pointer rounded border-neutral-border text-primary transition-colors focus:ring-primary/50"
                  checked={agreePersonalData}
                  onChange={(event) => setAgreePersonalData(event.target.checked)}
                />
                <span className="text-[13px] leading-[1.5] text-neutral-text-secondary dark:text-gray-400">
                  Я согласен на обработку персональных данных в соответствии с{" "}
                  <a href="/privacy" target="_blank" className="text-primary hover:underline">
                    Политикой конфиденциальности
                  </a>
                </span>
              </label>

              {registerError ? (
                <div className={ERROR_CLASS} role="alert">
                  <Icon name="error" className="text-[18px]" />
                  <span>{registerError}</span>
                </div>
              ) : null}

              {/* type="button" с явным обработчиком: iOS WebKit (Chrome на iOS)
                  иногда не поднимает submit у формы, скрытой при инициализации.
                  Enter в поле по-прежнему работает — его ловит onSubmit формы. */}
              <button
                type="button"
                disabled={!agreeTerms || !agreePersonalData || registerBusy}
                onClick={() => void submitRegister()}
                style={{ touchAction: "manipulation" }}
                className="flex h-12 w-full transform items-center justify-center rounded-lg bg-primary px-5 text-base font-bold leading-normal tracking-wide text-white shadow-md shadow-primary/20 transition-all duration-base active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100"
              >
                {registerBusy ? "Отправка кода..." : "Зарегистрироваться"}
              </button>
            </form>
          ) : (
            /* Шаг 2: подтверждение почты кодом. */
            <form
              className="flex flex-col gap-5"
              onSubmit={(event) => {
                event.preventDefault();
                void submitConfirm();
              }}
            >
              <div className="flex flex-col gap-2 text-center">
                <Icon name="mark_email_unread" className="mx-auto text-[40px] text-primary" />
                <p className="text-sm leading-relaxed text-neutral-text dark:text-gray-200">
                  Мы отправили 6-значный код на{" "}
                  <span className="font-semibold text-neutral-text dark:text-white">
                    {pendingReg.email}
                  </span>
                  . Введите его, чтобы завершить регистрацию.
                </p>
              </div>

              <div className="flex flex-col gap-2">
                <label className={LABEL_CLASS} htmlFor="reg-code">
                  Код из письма
                </label>
                <input
                  ref={codeInputRef}
                  className={`${INPUT_CLASS} px-4 text-center font-mono text-2xl tracking-[0.5em]`}
                  id="reg-code"
                  placeholder="••••••"
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength={6}
                  value={code}
                  onChange={(event) => setCode(event.target.value)}
                />
              </div>

              {confirmError ? (
                <div className={ERROR_CLASS} role="alert">
                  <Icon name="error" className="text-[18px]" />
                  <span>{confirmError}</span>
                </div>
              ) : null}

              <button type="submit" className={SUBMIT_CLASS} disabled={confirmBusy}>
                {confirmBusy ? "Подтверждение..." : "Подтвердить"}
              </button>

              <div className="flex items-center justify-between text-sm">
                <button
                  type="button"
                  onClick={() => {
                    setPendingReg(null);
                    setResendLeft(0);
                  }}
                  className="text-neutral-text-secondary transition-colors hover:text-primary dark:text-gray-400"
                >
                  ← Изменить email
                </button>
                <button
                  type="button"
                  disabled={resendLeft > 0}
                  onClick={() => void resendCode()}
                  className="text-primary hover:underline disabled:cursor-not-allowed disabled:text-neutral-text-secondary disabled:no-underline"
                >
                  {resendLeft > 0
                    ? `Отправить код повторно (${resendLeft})`
                    : "Отправить код повторно"}
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
