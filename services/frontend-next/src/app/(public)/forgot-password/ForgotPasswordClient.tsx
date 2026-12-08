"use client";

import { useCallback, useRef, useState } from "react";

import { Icon } from "@/components/icons";
import { CapWidget, type CapElement } from "@/components/site/CapWidget";
import {
  ERROR_CLASS,
  ICON_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  SUBMIT_CLASS,
} from "@/components/site/auth-form";
import {
  SERVER_UNAVAILABLE_MSG,
  authRequest,
  extractError,
  extractRateLimitMsg,
} from "@/lib/auth-client";

/**
 * Форма запроса ссылки восстановления — порт static/js/forgot-password.js.
 *
 * Что здесь важно и почему:
 *
 * 1. **Ответ сервера всегда одинаков.** `POST /api/auth/forgot-password`
 *    отвечает 200 и одним и тем же текстом, найден адрес или нет: иначе по
 *    реакции формы перебором вычисляются зарегистрированные почты. Значит,
 *    экран успеха ничего не обещает — он говорит «если адрес привязан».
 * 2. **Подсказка про непривязанную почту стоит рядом.** Регистрация
 *    исторически шла по логину и паролю, email необязателен, и у части
 *    аккаунтов его просто нет: письмо им не придёт никогда, а человек будет
 *    ждать. Текст одинаков для всех адресов, поэтому существование аккаунта он
 *    не раскрывает.
 * 3. **Ошибка сбрасывает капчу** — то же правило, что на входе: токен
 *    одноразовый, и вторая попытка со старым заведомо провалится.
 *
 * Тот же текст успеха api-server присылает в поле `msg`, и его здесь
 * намеренно не показывают: приезжает он одной строкой, а на экране это два
 * абзаца — обещание и подсказка. Склеенные в один они читаются как одно
 * длинное оправдание.
 */
export function ForgotPasswordClient({ capEndpoint }: { capEndpoint: string | null }) {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const capRef = useRef<CapElement | null>(null);
  const [capToken, setCapToken] = useState<string | null>(null);

  const fail = useCallback((message: string) => {
    setError(message);
    setCapToken(null);
    capRef.current?.reset?.();
  }, []);

  async function submit() {
    setError(null);

    const address = email.trim();
    if (!address) {
      fail("Введите адрес электронной почты");
      return;
    }
    if (capEndpoint && !capToken) {
      fail("Пожалуйста, пройдите проверку CAPTCHA");
      return;
    }

    setBusy(true);
    try {
      const res = await authRequest("/api/auth/forgot-password", {
        email: address,
        ...(capToken ? { cap_token: capToken } : {}),
      });

      if (res.ok) {
        setSent(true);
        return;
      }
      if (res.status === 429) {
        fail(await extractRateLimitMsg(res));
        return;
      }
      if (res.status >= 500) {
        // 503 здесь — это недоступный сервис капчи, а не отказ формы.
        fail(SERVER_UNAVAILABLE_MSG);
        return;
      }
      const data = await res.json().catch(() => null);
      fail(extractError(data, "Не удалось отправить письмо"));
    } catch {
      // Сюда приходят обрыв сети и таймаут authRequest. Это не отказ сервера, и
      // текст обязан отличаться: «данные неверны» человек стал бы исправлять.
      fail(SERVER_UNAVAILABLE_MSG);
    } finally {
      setBusy(false);
    }
  }

  if (sent) {
    return (
      <div className="flex flex-col items-center gap-4 py-4 text-center">
        <div className="flex h-14 w-14 items-center justify-center rounded-full bg-green-100 dark:bg-green-900/40">
          <Icon name="mark_email_read" className="text-[32px] text-green-600" />
        </div>
        <div>
          <p className="text-lg font-bold text-neutral-text dark:text-white">Проверьте почту</p>
          <p className="mt-1 text-sm text-neutral-text-secondary dark:text-gray-400">
            Если этот адрес привязан к аккаунту, мы отправили на него инструкции.
          </p>
          <p className="mt-3 text-sm text-neutral-text-secondary dark:text-gray-400">
            Не пришло письмо? Возможно, почта не была привязана к аккаунту. Войдите по логину и
            привяжите её в профиле.
          </p>
        </div>
        <a
          href="/login"
          className="inline-flex items-center gap-2 rounded-lg bg-primary px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-primary-dark"
        >
          <Icon name="login" className="text-[18px]" />
          Вернуться ко входу
        </a>
      </div>
    );
  }

  return (
    <form
      className="flex flex-col gap-5"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <div className="flex flex-col gap-2">
        <label className={LABEL_CLASS} htmlFor="email">
          Электронная почта
        </label>
        <div className="relative">
          <span className={ICON_CLASS}>
            <Icon name="mail" className="text-[20px]" />
          </span>
          <input
            autoComplete="email"
            className={`${INPUT_CLASS} pr-4 pl-11`}
            id="email"
            placeholder="name@example.com"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>
      </div>

      {capEndpoint ? (
        <CapWidget
          id="cap-widget"
          endpoint={capEndpoint}
          elementRef={capRef}
          onSolve={setCapToken}
        />
      ) : null}

      {error ? (
        <div className={ERROR_CLASS} role="alert">
          <Icon name="error" className="text-[18px]" />
          <span>{error}</span>
        </div>
      ) : null}

      <button type="submit" className={SUBMIT_CLASS} disabled={busy}>
        {busy ? (
          <>
            <Icon name="progress_activity" className="animate-spin text-[20px]" />
            Отправляем...
          </>
        ) : (
          "Отправить ссылку"
        )}
      </button>

      <a
        href="/login"
        className="text-center text-sm text-neutral-text-secondary transition-colors hover:text-primary dark:text-gray-400"
      >
        Вспомнили пароль? Войти
      </a>
    </form>
  );
}
