"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { FIELD } from "@/components/cabinet/sections";
import { CODE_LENGTH, CodeInput } from "@/components/ui/CodeInput";
import { FieldError } from "@/components/ui/PasswordField";
import { useToast } from "@/components/ui/Toast";
import { authedFetch, extractError } from "@/lib/auth-client";

import { SheetButton } from "./SheetButton";

/**
 * Привязка и смена почты — порт email-части account.js.
 *
 * Два шага: новый адрес и код из письма. Раньше их было три, и первым стояло
 * «текущее состояние»: серое поле с адресом и кнопка рядом. Состояние теперь
 * написано строкой на самой странице, а шторка занимается только тем, ради
 * чего её открыли.
 *
 * Шторка, а не разворачивающийся блок в карточке. На телефоне разворот
 * посреди списка уводит вниз всё, что было под ним, и человек теряет место,
 * куда смотрел. Рамка общая с загрузкой ролика и правкой точки продаж, и выше
 * 768px та же шторка встаёт диалогом посреди экрана.
 *
 * Текущий пароль спрашивается только при смене уже привязанного адреса. При
 * первичной привязке подтверждать нечего: почтой ещё никто не владеет, а
 * лишнее поле на этом шаге просто пугает.
 *
 * Состояние переживает закрытие: шторка не размонтируется, и человек,
 * закрывший её на шаге кода, чтобы прочитать письмо, возвращается туда же, а
 * не к пустому полю адреса.
 */

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
/** Столько же, сколько в оригинале. Серверный антиспам считает свой срок сам. */
const RESEND_COOLDOWN = 45;

type Step = "edit" | "code";

export function EmailSheet({
  open,
  onClose,
  email,
  onEmailChange,
}: {
  open: boolean;
  onClose: () => void;
  email: string | null;
  onEmailChange: (email: string) => void;
}) {
  const toast = useToast();
  const [step, setStep] = useState<Step>("edit");

  const [newEmail, setNewEmail] = useState("");
  const [password, setPassword] = useState("");
  const [emailError, setEmailError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  // `pending` — адрес, который сейчас подтверждается; пароль нужен повторной
  // отправке, иначе она получила бы 401 на смене адреса.
  const [pending, setPending] = useState<{ email: string; password: string | null } | null>(null);
  const [code, setCode] = useState("");
  const [codeAttempt, setCodeAttempt] = useState(0);
  const [codeError, setCodeError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [cooldown, setCooldown] = useState(0);

  const has = Boolean(email);

  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = setTimeout(() => setCooldown((left) => left - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  function backToEdit() {
    setCooldown(0);
    setEmailError(null);
    setPasswordError(null);
    setStep("edit");
  }

  async function requestCode(target?: { email: string; password: string | null }) {
    const value = target?.email ?? newEmail.trim();
    const pwd = target ? target.password : has ? password : null;

    if (!target) {
      if (!EMAIL_RE.test(value)) {
        setEmailError("Введите корректный адрес, например name@company.ru");
        return;
      }
      if (email && value.toLowerCase() === email.toLowerCase()) {
        setEmailError("Эта почта уже привязана к аккаунту");
        return;
      }
      if (has && !pwd) {
        setPasswordError("Введите текущий пароль");
        return;
      }
      setEmailError(null);
      setPasswordError(null);
    }

    setSending(true);
    try {
      const response = await authedFetch("/api/users/me/email/request", {
        method: "POST",
        json: pwd ? { new_email: value, password: pwd } : { new_email: value },
      });

      if (!response) {
        const message = "Не удалось подключиться к серверу";
        if (target) setCodeError(message);
        else setEmailError(message);
        return;
      }

      if (!response.ok) {
        const data = await response.json().catch(() => null);
        const detail = extractError(data, "Не удалось отправить код");
        if (target) {
          // Повторную отправку не блокируем: причина отказа может быть
          // временной (лимит), и кнопку надо оставить рабочей.
          setCodeError(detail);
        } else if (pwd && (response.status === 401 || /парол/i.test(detail))) {
          // Ошибку пароля показываем под полем пароля, а не под адресом:
          // иначе человек правит адрес, в котором опечатки нет.
          setPasswordError(detail);
        } else {
          setEmailError(detail);
        }
        return;
      }

      setPending({ email: value, password: pwd });
      setCode("");
      setCodeAttempt((n) => n + 1);
      setCodeError(null);
      setStep("code");
      setCooldown(RESEND_COOLDOWN);
      if (target) toast(`Код отправлен повторно на ${value}`);
    } finally {
      setSending(false);
    }
  }

  async function confirmCode() {
    if (code.length < CODE_LENGTH) {
      setCodeError("Введите все 6 цифр кода");
      return;
    }
    setCodeError(null);
    setConfirming(true);
    const hadEmail = has;
    try {
      const response = await authedFetch("/api/users/me/email/confirm", {
        method: "POST",
        json: { code },
      });

      if (!response) {
        setCodeError("Не удалось подключиться к серверу");
        return;
      }

      if (!response.ok) {
        const data = await response.json().catch(() => null);
        setCodeError(extractError(data, "Неверный код подтверждения"));
        return;
      }

      const data = (await response.json().catch(() => null)) as { email?: string } | null;
      onEmailChange(data?.email || pending?.email || "");
      setPending(null);
      setCooldown(0);
      setNewEmail("");
      setPassword("");
      setStep("edit");
      onClose();
      toast(hadEmail ? "Почта изменена" : "Почта подтверждена и привязана к аккаунту");
    } finally {
      setConfirming(false);
    }
  }

  const onCodeStep = step === "code" && pending !== null;

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={onCodeStep ? "Подтвердите почту" : has ? "Смена почты" : "Привязка почты"}
      subtitle={
        onCodeStep && pending
          ? `Код отправлен на ${pending.email}`
          : "Адрес для входа и писем о заказах"
      }
      footer={
        onCodeStep ? (
          <SheetButton
            onClick={() => void confirmCode()}
            busy={confirming}
            disabled={code.length < CODE_LENGTH}
            icon="check"
          >
            {confirming ? "Проверяем…" : "Подтвердить"}
          </SheetButton>
        ) : (
          <SheetButton onClick={() => void requestCode()} busy={sending} icon="send">
            {sending ? "Отправляем…" : "Отправить код"}
          </SheetButton>
        )
      }
    >
      {onCodeStep && pending ? (
        <div className="flex flex-col gap-4">
          <CodeInput
            key={codeAttempt}
            autoFocus
            onChange={(value) => {
              setCode(value);
              setCodeError(null);
            }}
            onSubmit={() => void confirmCode()}
          />

          <FieldError>{codeError}</FieldError>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <button
              type="button"
              disabled={cooldown > 0 || sending}
              onClick={() => void requestCode(pending)}
              className="text-sm font-bold text-primary transition-colors disabled:cursor-default disabled:font-medium disabled:text-gray-400 md:hover:text-primary-dark"
            >
              {cooldown > 0 ? `Отправить снова через ${cooldown} с` : "Отправить код снова"}
            </button>
            <button
              type="button"
              onClick={backToEdit}
              className="text-sm font-medium text-neutral-text-secondary transition-colors md:hover:text-neutral-text"
            >
              Изменить адрес
            </button>
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-3.5">
          {has ? (
            <div>
              <label
                htmlFor="email-current-password"
                className="mb-1.5 block text-xs font-medium text-gray-500"
              >
                Текущий пароль
              </label>
              <input
                id="email-current-password"
                type="password"
                value={password}
                autoComplete="current-password"
                placeholder="Введите пароль"
                onChange={(event) => {
                  setPassword(event.target.value);
                  setPasswordError(null);
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    void requestCode();
                  }
                }}
                className={FIELD}
              />
              <div className="mt-1.5">
                <FieldError>{passwordError}</FieldError>
              </div>
            </div>
          ) : null}

          <div>
            <label htmlFor="email-new" className="mb-1.5 block text-xs font-medium text-gray-500">
              {has ? "Новый адрес" : "Адрес почты"}
            </label>
            <input
              id="email-new"
              type="email"
              inputMode="email"
              value={newEmail}
              autoComplete="email"
              placeholder="name@company.ru"
              onChange={(event) => {
                setNewEmail(event.target.value);
                setEmailError(null);
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  void requestCode();
                }
              }}
              className={FIELD}
            />
            <div className="mt-1.5">
              <FieldError>{emailError}</FieldError>
            </div>
          </div>

          <p className="text-[13px] leading-snug text-gray-400">
            Отправим на этот адрес код из шести цифр.
          </p>
        </div>
      )}
    </BottomSheet>
  );
}
