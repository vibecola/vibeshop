"use client";

import { useId, useState } from "react";

/**
 * Поле пароля с переключателем видимости и индикатором надёжности.
 *
 * В Jinja этот кусок был написан трижды: в account.html, в
 * account_settings_modal.html и в форме входа, — и все три раза со своей
 * разметкой глазка. Расчёт надёжности при этом разошёлся по-настоящему:
 * account.js считал по четырём признакам и понимал кириллицу, модалка — по
 * пяти и только латиницу, так что один и тот же пароль получал разные оценки
 * на соседних экранах. Здесь остался вариант из account.js: он строже (12
 * символов — отдельный балл) и не называет «Пароль123!» слабым только за то,
 * что буквы русские.
 */

const COLORS = ["", "bg-red-400", "bg-amber-400", "bg-green-400", "bg-green-500"];
const LABELS = ["", "Слабый", "Нормальный", "Хороший", "Надёжный"];
const LABEL_COLORS = ["", "text-red-500", "text-amber-600", "text-green-600", "text-green-700"];

/** 1..4 для непустого пароля, 0 для пустого. */
export function passwordStrength(value: string): number {
  if (!value) return 0;
  let score = 0;
  if (value.length >= 8) score++;
  if (value.length >= 12) score++;
  if (/[A-ZА-ЯЁ]/.test(value) && /[a-zа-яё]/.test(value)) score++;
  if (/\d/.test(value) && /[^A-Za-zА-Яа-яЁё0-9]/.test(value)) score++;
  // Непустой пароль всегда получает хотя бы один сегмент: пустая шкала над
  // заполненным полем читается как «поле не увидели».
  return Math.max(1, score);
}

export function PasswordStrengthBar({ value }: { value: string }) {
  const score = passwordStrength(value);
  if (!score) return null;

  return (
    <div className="mt-2">
      <div className="mb-1 flex gap-1">
        {[0, 1, 2, 3].map((index) => (
          <div
            key={index}
            className={`h-1 flex-1 rounded-full transition-colors duration-slow ${
              index < score ? COLORS[score] : "bg-gray-200"
            }`}
          />
        ))}
      </div>
      <span className={`text-xs font-medium ${LABEL_COLORS[score]}`}>{LABELS[score]}</span>
    </div>
  );
}

type Props = {
  label: React.ReactNode;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  autoComplete?: string;
  /** Показывать шкалу надёжности — только у поля нового пароля. */
  strength?: boolean;
  autoFocus?: boolean;
  onEnter?: () => void;
};

export function PasswordField({
  label,
  value,
  onChange,
  placeholder,
  autoComplete = "current-password",
  strength = false,
  autoFocus = false,
  onEnter,
}: Props) {
  const id = useId();
  const [shown, setShown] = useState(false);

  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-xs font-medium text-gray-500">
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          type={shown ? "text" : "password"}
          value={value}
          autoComplete={autoComplete}
          autoFocus={autoFocus}
          placeholder={placeholder}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && onEnter) {
              event.preventDefault();
              onEnter();
            }
          }}
          className="block min-h-[46px] w-full rounded-lg border-none bg-[#f0f2f4] py-2.5 pl-4 pr-10 text-[15px] text-gray-900 transition-all placeholder:text-gray-400 focus:bg-white focus:ring-2 focus:ring-primary md:min-h-0 md:text-sm"
        />
        <button
          type="button"
          onClick={() => setShown((current) => !current)}
          aria-label={shown ? "Скрыть пароль" : "Показать пароль"}
          className="absolute inset-y-0 right-0 flex items-center pr-3 text-gray-400 transition-colors hover:text-gray-600"
        >
          <span className="material-symbols-outlined text-[20px] md:text-[18px]">
            {shown ? "visibility_off" : "visibility"}
          </span>
        </button>
      </div>
      {strength ? <PasswordStrengthBar value={value} /> : null}
    </div>
  );
}

/** Строка ошибки под полем — та же вёрстка, что была у `.err-text` в шаблонах. */
export function FieldError({ children }: { children: React.ReactNode }) {
  if (!children) return null;
  return (
    <p className="flex items-center gap-1 text-xs text-red-500">
      <span className="material-symbols-outlined text-[14px]">error</span>
      <span>{children}</span>
    </p>
  );
}
