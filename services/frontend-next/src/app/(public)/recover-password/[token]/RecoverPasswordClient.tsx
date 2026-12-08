"use client";

import { useState } from "react";

import { Icon } from "@/components/icons";
import {
  ERROR_CLASS,
  ICON_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  SUBMIT_CLASS,
  TOGGLE_CLASS,
} from "@/components/site/auth-form";
import { SERVER_UNAVAILABLE_MSG, authRequest, extractError } from "@/lib/auth-client";

/**
 * Форма смены пароля по токену — порт static/js/recover-password.js.
 *
 * Три исхода вместо двух. Обычная ошибка (пароли не совпали, сервер не
 * ответил) остаётся строкой под полями: форма на месте, человек исправляет и
 * пробует снова. Мёртвая ссылка — отдельное состояние без формы: исправлять в
 * ней нечего, повторная отправка того же токена даст тот же отказ, и форма
 * рядом с приговором читается как «попробуйте ещё раз».
 *
 * Глазок один на оба поля, как в оригинале: пароль здесь набирают дважды, и
 * показывать первый, пока второй звёздочки, незачем.
 */

/**
 * Отказы, после которых ссылка мертва.
 *
 * Сверено с `reset_password` в api-server/app/services/password_reset.py: там
 * это три HTTPException с этими текстами и статусом 400 плюс «Токен не найден»
 * с 404. Кодов ошибок у ручки нет, различить исходы можно только по тексту —
 * поэтому строки продублированы здесь, а не выведены. Разойдись они, страница
 * не соврёт: неузнанный отказ покажется обычной ошибкой под формой, то есть
 * человек увидит текст сервера и кнопку повтора.
 */
const DEAD_LINK_MARKERS = ["истёк", "использован", "Неверный формат"];

export function RecoverPasswordClient({ token }: { token: string }) {
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [shown, setShown] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [deadLink, setDeadLink] = useState<string | null>(null);

  async function submit() {
    setError(null);

    if (!password || !confirm) {
      setError("Заполните все поля");
      return;
    }
    if (password !== confirm) {
      setError("Новые пароли не совпадают");
      return;
    }
    if (password.length < 8) {
      setError("Новый пароль должен быть не менее 8 символов");
      return;
    }

    setBusy(true);
    try {
      const res = await authRequest("/api/auth/reset-password", {
        token,
        new_password: password,
        confirm_new_password: confirm,
      });

      if (res.ok) {
        setDone(true);
        return;
      }
      if (res.status >= 500) {
        setError(SERVER_UNAVAILABLE_MSG);
        return;
      }

      const data = await res.json().catch(() => null);
      const message = extractError(data, "Не удалось изменить пароль");

      if (res.status === 404) {
        setDeadLink("Ссылка для смены пароля не найдена");
        return;
      }
      if (res.status === 400 && DEAD_LINK_MARKERS.some((marker) => message.includes(marker))) {
        setDeadLink(message);
        return;
      }
      setError(message);
    } catch {
      setError(SERVER_UNAVAILABLE_MSG);
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <div className="flex flex-col items-center gap-4 py-4 text-center">
        <div className="flex h-14 w-14 items-center justify-center rounded-full bg-green-100 dark:bg-green-900/40">
          <Icon name="check_circle" className="text-[32px] text-green-600" />
        </div>
        <div>
          <p className="text-lg font-bold text-neutral-text dark:text-white">Пароль изменён</p>
          <p className="mt-1 text-sm text-neutral-text-secondary dark:text-gray-400">
            Теперь можно войти с новым паролем
          </p>
        </div>
        <a
          href="/login"
          className="inline-flex items-center gap-2 rounded-lg bg-primary px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-primary-dark"
        >
          <Icon name="login" className="text-[18px]" />
          Войти
        </a>
      </div>
    );
  }

  if (deadLink) {
    return (
      <div className="flex flex-col items-center gap-4 py-4 text-center">
        <div className="flex h-14 w-14 items-center justify-center rounded-full bg-red-100 dark:bg-red-900/40">
          <Icon name="link_off" className="text-[32px] text-red-500" />
        </div>
        <div>
          <p className="text-lg font-bold text-neutral-text dark:text-white">
            Ссылка недействительна
          </p>
          <p className="mt-1 text-sm text-neutral-text-secondary dark:text-gray-400">{deadLink}</p>
        </div>
        {/* Тупика здесь быть не должно: мёртвая ссылка означает «запросите
            новую», а не «идите искать форму сами». В шаблоне этой кнопки не
            было, и человек упирался в приговор без единого выхода. */}
        <a
          href="/forgot-password"
          className="inline-flex items-center gap-2 rounded-lg bg-primary px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-primary-dark"
        >
          <Icon name="lock_reset" className="text-[18px]" />
          Запросить новую ссылку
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
        <label className={LABEL_CLASS} htmlFor="new-password">
          Новый пароль
        </label>
        <div className="relative">
          <span className={ICON_CLASS}>
            <Icon name="lock_open" className="text-[20px]" />
          </span>
          <input
            autoComplete="new-password"
            className={`${INPUT_CLASS} pr-12 pl-11`}
            id="new-password"
            placeholder="Минимум 8 символов"
            type={shown ? "text" : "password"}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <button
            type="button"
            className={TOGGLE_CLASS}
            onClick={() => setShown((visible) => !visible)}
            aria-label={shown ? "Скрыть пароль" : "Показать пароль"}
          >
            <Icon name={shown ? "visibility" : "visibility_off"} className="text-[20px]" />
          </button>
        </div>
      </div>

      <div className="flex flex-col gap-2">
        <label className={LABEL_CLASS} htmlFor="confirm-password">
          Повтор нового пароля
        </label>
        <div className="relative">
          <span className={ICON_CLASS}>
            <Icon name="lock_open" className="text-[20px]" />
          </span>
          <input
            autoComplete="new-password"
            className={`${INPUT_CLASS} pr-4 pl-11`}
            id="confirm-password"
            placeholder="Повторите новый пароль"
            type={shown ? "text" : "password"}
            value={confirm}
            onChange={(event) => setConfirm(event.target.value)}
          />
        </div>
      </div>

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
            Изменяем...
          </>
        ) : (
          "Изменить пароль"
        )}
      </button>
    </form>
  );
}
