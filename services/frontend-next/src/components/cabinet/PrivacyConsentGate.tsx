"use client";

import { useState } from "react";

import { apiFetch, errorFrom } from "@/lib/auth-client";

import { BottomSheet } from "./BottomSheet";

/**
 * Обязательное согласие с политикой конфиденциальности после входа в кабинет.
 *
 * Показывается компании и специалисту, пока они не приняли текущую редакцию
 * (`privacy_consent_required` из `/api/users/me`). Окно не закрывается ни
 * крестиком, ни свайпом, ни Esc: без согласия кабинет не работает. Кнопка
 * неактивна, пока не отмечена галочка: согласие отмечают, а не пролистывают.
 *
 * Редакция уходит на сервер вместе с согласием. Если на сервере уже другая,
 * он отвечает 409, и человек видит просьбу обновить страницу: согласие на
 * текст, которого он не видел, не засчитывается.
 */

const PRIMARY =
  "flex h-12 w-full items-center justify-center rounded-lg bg-primary px-3 text-[15px] font-bold text-white transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-50";

export function PrivacyConsentGate({ version }: { version: string }) {
  const [open, setOpen] = useState(true);
  const [checked, setChecked] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const accept = async () => {
    if (!checked || saving) return;
    setSaving(true);
    setError(null);
    const response = await apiFetch("/api/users/me/privacy-consent", {
      method: "POST",
      body: { version, accepted: true },
    });
    setSaving(false);
    if (!response || !response.ok) {
      setError(await errorFrom(response, "Не удалось сохранить согласие. Попробуйте ещё раз"));
      return;
    }
    setOpen(false);
  };

  return (
    <BottomSheet
      open={open}
      onClose={() => undefined}
      dismissible={false}
      title="Политика конфиденциальности"
      subtitle="Чтобы продолжить работу в кабинете, подтвердите согласие"
      footer={
        <button type="button" onClick={() => void accept()} disabled={!checked || saving} className={PRIMARY}>
          {saving ? "Сохраняем…" : "Продолжить"}
        </button>
      }
    >
      <div className="flex flex-col gap-4 text-[15px] leading-relaxed text-gray-700">
        <p>
          Мы обновили политику конфиденциальности. В ней описано, какие данные мы
          обрабатываем и как публикуем профили специалистов и их работы.
        </p>
        <p>
          <a
            href="/privacy"
            target="_blank"
            rel="noopener"
            className="font-bold text-primary underline underline-offset-2"
          >
            Открыть политику конфиденциальности
          </a>
        </p>

        <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-gray-200 bg-gray-50 p-3.5">
          <input
            type="checkbox"
            checked={checked}
            onChange={(event) => setChecked(event.target.checked)}
            className="mt-0.5 size-5 shrink-0 accent-primary"
          />
          <span>
            Я прочитал(а) политику конфиденциальности и даю согласие на обработку
            моих персональных данных на её условиях.
          </span>
        </label>

        {error ? (
          <p role="alert" className="text-sm font-medium text-red-600">
            {error}
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}
